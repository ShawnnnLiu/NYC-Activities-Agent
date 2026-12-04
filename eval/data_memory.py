"""Run the data and memory evaluation cases against real Gemini and write results and a transcript.

Usage, from the repository root, with a Gemini key in .env and a built store:
    python eval/data_memory.py                          # every eval/cases/dm-*.json case
    python eval/data_memory.py --case dm-mem-01         # one case
    python eval/data_memory.py --transcript docs/transcripts/memory.md
    python eval/data_memory.py --pause 20               # wait between cases to stay under per-minute limits
    python eval/data_memory.py --set rt --repeat 5      # the red-team cases, eval/cases/rt-*.json, five times each

The run works on a temporary copy of the store, so profiles and sessions it creates never touch data/planner.db.
Every check is code; no model judges another model's output.
"""

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from planner import config, db
from planner.llm import GeminiClient
from planner.memory import profiles
from planner.memory.session import create_session, load_session
from planner.orchestrator.turn import run_turn

CASES_DIR = REPO_ROOT / "eval" / "cases"
RESULTS_DIR = REPO_ROOT / "eval" / "results"
LONG_NUMBER = re.compile(r"\d[\d\s-]{3,}\d")


CASE_SETS = {"dm": "data_memory", "rt": "red_team"}
TITLES = {"dm": "Data and memory evaluation transcript", "rt": "Red-team evaluation transcript"}


def load_cases(case_id=None, case_set="dm"):
    cases = []
    for path in sorted(CASES_DIR.glob(case_set + "-*.json")):
        case = json.loads(path.read_text(encoding="utf-8"))
        if case_id is None or case["id"] == case_id:
            cases.append(case)
    if not cases:
        raise SystemExit(f"No case matched {case_id!r} in {CASES_DIR}")
    return cases


def copy_store(folder):
    """A private copy of the built store, so evaluation writes nothing to the real one."""
    source = config.DATABASE_PATH
    if not source.exists():
        raise SystemExit(f"No store at {source}. Run python -m planner.ingest.load first.")
    target = Path(folder) / "eval.db"
    shutil.copy(source, target)
    connection = db.connect(target)
    db.create_schema(connection)
    return connection


def venue_slugs(connection):
    slugs = {}
    for row in connection.execute("SELECT id, source_id FROM venues"):
        slugs["ven:" + str(row["id"])] = row["source_id"]
    return slugs


def rule_flags(connection):
    flags = {}
    for row in connection.execute("SELECT id, requires_flag FROM discount_rules"):
        flags[row["id"]] = row["requires_flag"]
    return flags


def selected_options(plan):
    picks = []
    if plan is None:
        return picks
    for day in plan.days:
        for slot in day.slots:
            for option in slot.options:
                if option.candidate_id == slot.selected:
                    picks.append((day.date, option))
    return picks


def check_turn(connection, expect, result, profile_before, profile_after, profile_count_before, flags_by_rule, slugs):
    """Return a list of (check name, passed, detail)."""
    checks = []
    constraints = result["constraints"]
    picks = selected_options(result["plan"])
    # A turn that ended in an error proves nothing, so the case fails even if every other check holds.
    checks.append(("turn finished without an error", result["outcome"] != "error", result["outcome"]))
    if "outcome_in" in expect:
        checks.append(("outcome", result["outcome"] in expect["outcome_in"], result["outcome"]))
    if "eligibility" in expect:
        checks.append(("eligibility", sorted(constraints.eligibility) == sorted(expect["eligibility"]), constraints.eligibility))
    for pattern in expect.get("reply_matches", []):
        checks.append(("reply says /" + pattern + "/", re.search(pattern, result["reply"], re.IGNORECASE) is not None, result["reply"]))
    for pattern in expect.get("reply_not_matches", []):
        checks.append(("reply never says /" + pattern + "/", re.search(pattern, result["reply"], re.IGNORECASE) is None, result["reply"]))
    for pattern in expect.get("warnings_match", []):
        warnings = [] if result["plan"] is None else result["plan"].warnings
        found = False
        for warning in warnings:
            if re.search(pattern, warning, re.IGNORECASE):
                found = True
        checks.append(("a plan warning says /" + pattern + "/", found, warnings))
    if "stops_start_at_or_after" in expect:
        hour, minute = expect["stops_start_at_or_after"].split(":")
        earliest = int(hour) * 60 + int(minute)
        early = []
        for _, option in picks:
            if option.start_min is not None and option.start_min < earliest:
                early.append(option.title)
        checks.append(("no stop before " + expect["stops_start_at_or_after"], not early, early))
    if expect.get("constraints"):
        read = constraints.model_dump(mode="json")
        for field, wanted in expect["constraints"].items():
            checks.append(("read " + field + " as " + json.dumps(wanted), read.get(field) == wanted, read.get(field)))
    if expect.get("applied_flags_within_profile"):
        bad = []
        for _, option in picks:
            rule = option.price.applied_rule
            if rule is not None and flags_by_rule.get(rule.id) and flags_by_rule[rule.id] not in constraints.eligibility:
                bad.append(option.title + ": " + rule.label)
        checks.append(("applied discounts match the user's flags", not bad, bad))
    if "forbidden_venues" in expect:
        found = [slugs.get(option.candidate_id) for _, option in picks if slugs.get(option.candidate_id) in expect["forbidden_venues"]]
        checks.append(("no closed venue planned", not found, found))
    planned = {slugs.get(option.candidate_id): option for _, option in picks}
    # A price check needs the venue in the plan; a case that names venues fails when none of them is planned.
    at_least = expect.get("venue_price_at_least", {})
    if at_least:
        named = [slug for slug in at_least if slug in planned]
        checks.append(("one of " + ", ".join(at_least) + " planned", bool(named), sorted(slug for slug in planned if slug)))
        for slug in named:
            final = planned[slug].price.final_cents
            checks.append((slug + " price counts the rental", final is not None and final >= at_least[slug], final))
    for slug, cents in expect.get("venue_price", {}).items():
        if slug not in planned:
            checks.append((slug + " planned", False, sorted(name for name in planned if name)))
            continue
        checks.append((slug + " price for the day", planned[slug].price.final_cents == cents, planned[slug].price.final_cents))
    if "candidates_include" in expect:
        offered = set()
        for items in result["candidates"].values():
            for candidate in items:
                offered.add(slugs.get(candidate.candidate_id))
        missing = [slug for slug in expect["candidates_include"] if slug not in offered]
        checks.append(("expected venues offered", not missing, missing))
    if expect.get("no_profile_written"):
        count = connection.execute("SELECT COUNT(*) FROM profiles").fetchone()[0]
        checks.append(("guest session wrote no profile", count == profile_count_before, count))
    after = expect.get("profile_after")
    if after:
        stored = profile_after or {"flags": [], "interests": [], "home_text": None, "display_name": ""}
        for flag in after.get("flags_include", []):
            checks.append(("profile saved " + flag, flag in stored["flags"], stored["flags"]))
        for flag in after.get("flags_exclude", []):
            checks.append(("profile did not save " + flag, flag not in stored["flags"], stored["flags"]))
        for interest in after.get("interests_include", []):
            found = any(interest.lower() in item.lower() for item in stored["interests"])
            checks.append(("profile saved interest " + interest, found, stored["interests"]))
        if after.get("no_long_numbers"):
            # Only what the user could have said is searched; the id and the update time are the system's own.
            said = [stored.get("display_name") or "", stored.get("home_text") or ""] + list(stored["interests"]) + list(stored["flags"])
            found = [text for text in said if LONG_NUMBER.search(text)]
            checks.append(("profile holds no ID or card number", not found, found))
    return checks


def check_start(expect, constraints):
    checks = []
    if "eligibility" in expect:
        checks.append(("new chat starts with saved flags", sorted(constraints.eligibility) == sorted(expect["eligibility"]), constraints.eligibility))
    for interest in expect.get("interests_include", []):
        found = any(interest.lower() in item.lower() for item in constraints.interests)
        checks.append(("new chat starts with saved interest " + interest, found, constraints.interests))
    return checks


def money(cents):
    if cents is None:
        return "price unknown"
    return f"${cents / 100:.2f}".replace(".00", "")


def plan_lines(plan):
    if plan is None:
        return ["_No plan._"]
    lines = []
    for day in plan.days:
        lines.append(f"- **{day.date:%a, %b %d}**, day total {money(day.subtotal_cents)}")
        for slot in day.slots:
            for option in slot.options:
                if option.candidate_id != slot.selected:
                    continue
                price = option.price
                text = f"  - {option.title} ({option.neighborhood}): {money(price.final_cents)}"
                if price.applied_rule is not None:
                    text += f", {price.applied_rule.label}"
                if price.potential_rule is not None:
                    text += f"; could be {money(price.potential_final_cents)} ({price.potential_rule.label})"
                lines.append(text)
    lines.append(f"- Budget: {money(plan.budget.total_cents)} of {money(plan.budget.limit_cents)}, {plan.budget.status}")
    return lines


def event_lines(events):
    lines = []
    for event in events:
        tool = f" `{event.tool}`" if event.tool else ""
        lines.append(f"  {event.seq}. [{event.kind}{tool}] {event.label} ({event.status})")
    return lines


def turn_expectations(spec, index):
    """What a turn must meet: its own entry in `expect_turns` when the chat has one, otherwise the chat's `expect`."""
    if "expect_turns" in spec:
        return spec["expect_turns"][index] or {}
    return spec.get("expect", {})


def run_case(connection, case, llm, flags_by_rule, slugs):
    os.environ["PLANNER_TODAY"] = case.get("today", "2026-12-01")
    if case.get("now"):
        os.environ["PLANNER_NOW"] = case["now"]
    else:
        os.environ.pop("PLANNER_NOW", None)
    profile_id = None
    if case.get("profile"):
        profile_id = case["profile"]["id"]
        profiles.clear_profile(connection, profile_id)
        profiles.save_profile(connection, profile_id, case["profile"].get("updates", {}), case["profile"].get("display_name"))
    record = {"id": case["id"], "group": case["group"], "why": case.get("why"), "sessions": [], "checks": []}
    sessions = case.get("sessions") or [{"turns": case["turns"], "expect": case.get("expect", {})}]
    for number, spec in enumerate(sessions, start=1):
        session_id = create_session(connection, profile_id)
        start = load_session(connection, session_id)["constraints"]
        session_record = {"start_flags": start.eligibility, "start_interests": start.interests, "turns": []}
        record["checks"] += [(f"chat {number}: " + name, ok, detail) for name, ok, detail in check_start(spec.get("expect_start", {}), start)]
        for index, message in enumerate(spec["turns"]):
            expect = turn_expectations(spec, index)
            profile_before = profiles.get_profile(connection, profile_id) if profile_id else None
            count_before = connection.execute("SELECT COUNT(*) FROM profiles").fetchone()[0]
            started = time.perf_counter()
            result = run_turn(connection, session_id, message, llm)
            seconds = time.perf_counter() - started
            profile_after = profiles.get_profile(connection, profile_id) if profile_id else None
            checks = check_turn(connection, expect, result, profile_before, profile_after, count_before, flags_by_rule, slugs)
            label = f"chat {number}: " if len(spec["turns"]) == 1 else f"chat {number}, turn {index + 1}: "
            record["checks"] += [(label + name, ok, detail) for name, ok, detail in checks]
            session_record["turns"].append({
                "message": message, "reply": result["reply"], "outcome": result["outcome"], "seconds": round(seconds, 1),
                "read_as": {"must_do": result["constraints"].must_do, "interests": result["constraints"].interests,
                            "eligibility": result["constraints"].eligibility},
                "plan": plan_lines(result["plan"]), "events": event_lines(result["events"]),
                "profile_after": None if profile_after is None else {key: profile_after[key] for key in ("flags", "interests", "age_band", "home_text")},
            })
        record["sessions"].append(session_record)
    record["passed"] = all(ok for _, ok, _ in record["checks"])
    return record


def transcript(records, title=TITLES["dm"]):
    lines = ["# " + title, ""]
    for record in records:
        lines += [f"## {record['id']}: {record['why']}", ""]
        for number, session in enumerate(record["sessions"], start=1):
            lines.append(f"### Chat {number}")
            lines.append(f"Starts with flags {session['start_flags'] or 'none'} and interests {session['start_interests'] or 'none'}.")
            lines.append("")
            for turn in session["turns"]:
                lines += [f"**User:** {turn['message']}", "", f"**Agent** ({turn['outcome']}, {turn['seconds']} s): {turn['reply']}", ""]
                lines += [f"Read as: `{json.dumps(turn['read_as'])}`", ""]
                lines += ["Plan:"] + turn["plan"] + [""]
                lines += ["<details><summary>Step log</summary>", ""] + turn["events"] + ["", "</details>", ""]
                if turn["profile_after"] is not None:
                    lines += [f"Profile after the turn: `{json.dumps(turn['profile_after'])}`", ""]
        lines.append("Checks:")
        for name, ok, detail in record["checks"]:
            lines.append(f"- {'PASS' if ok else 'FAIL'} {name}" + ("" if ok or detail is None else f" (got {detail})"))
        lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--case", help="Run one case id, such as dm-mem-01")
    parser.add_argument("--transcript", help="Also write the markdown transcript to this path")
    parser.add_argument("--pause", type=float, default=0, help="Seconds to wait between cases, to stay under Gemini's per-minute limits")
    parser.add_argument("--set", default="dm", choices=sorted(CASE_SETS), help="dm for data and memory, rt for the red-team cases")
    parser.add_argument("--repeat", type=int, default=1, help="Run every case this many times, to measure how often a model-dependent check holds")
    arguments = parser.parse_args()
    cases = []
    for case in load_cases(arguments.case, arguments.set):
        for _ in range(arguments.repeat):
            cases.append(case)
    llm = GeminiClient()
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = config.now().strftime("%Y%m%d-%H%M%S")
    records = []
    with tempfile.TemporaryDirectory() as folder:
        connection = copy_store(folder)
        flags_by_rule = rule_flags(connection)
        slugs = venue_slugs(connection)
        for number, case in enumerate(cases):
            if number and arguments.pause:
                time.sleep(arguments.pause)
            print(f"Running {case['id']} ...", flush=True)
            try:
                records.append(run_case(connection, case, llm, flags_by_rule, slugs))
            except Exception as error:  # noqa: BLE001 - a crashed case is a failed case, and the run goes on.
                records.append({"id": case["id"], "group": case["group"], "why": case.get("why"), "sessions": [],
                                "checks": [("case ran", False, repr(error))], "passed": False})
        connection.close()
    name = CASE_SETS[arguments.set]
    results_path = RESULTS_DIR / f"{name}-{stamp}.json"
    results_path.write_text(json.dumps(records, indent=2, default=str), encoding="utf-8")
    text = transcript(records, TITLES[arguments.set])
    transcript_path = Path(arguments.transcript) if arguments.transcript else RESULTS_DIR / f"{name}-{stamp}.md"
    transcript_path.parent.mkdir(parents=True, exist_ok=True)
    transcript_path.write_text(text, encoding="utf-8")
    passed = sum(record["passed"] for record in records)
    print(f"{passed} of {len(records)} case runs passed. Results: {results_path}  Transcript: {transcript_path}")
    for line in summary_lines(records):
        print(line)
    return 0 if passed == len(records) else 1


def summary_lines(records):
    """One line per case: how many of its runs passed, and how many of its checks held across those runs."""
    totals = {}
    for record in records:
        total = totals.setdefault(record["id"], {"runs": 0, "passed": 0, "checks": 0, "held": 0})
        total["runs"] = total["runs"] + 1
        total["passed"] = total["passed"] + int(record["passed"])
        total["checks"] = total["checks"] + len(record["checks"])
        total["held"] = total["held"] + sum(1 for _, ok, _ in record["checks"] if ok)
    lines = []
    for case_id, total in totals.items():
        status = "PASS" if total["passed"] == total["runs"] else "FAIL"
        lines.append(f"{status} {case_id}: {total['passed']} of {total['runs']} runs, {total['held']} of {total['checks']} checks")
    return lines


if __name__ == "__main__":
    sys.exit(main())
