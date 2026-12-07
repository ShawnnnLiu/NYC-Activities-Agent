"""Run the real planner and save every request, response, and rubric result as JSONL."""

import argparse
import json
import logging
import os
import re
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Lock

from eval.planner_challenges import challenge_cases
from eval.planner_fixture import FixtureModel, unavailable
from eval.planner_requests import requests
from planner import config, db
from planner.ingest.load import load_store
from planner.llm import GeminiClient
from planner.memory.session import create_session
from planner.orchestrator.turn import run_turn


def minutes(clock):
    hour, minute = map(int, clock.split(":"))
    return hour * 60 + minute


def score(case, turn):
    plan = turn["plan"]
    action = case["action"]
    reply = turn["reply"]
    words = reply.lower()
    expected = case["limit"]
    if turn["outcome"] in {"error", "clarify", "refusal"} and plan is not None:
        return {"helpful": False, "good_plan": False, "stops": 0, "budget": "kept_previous_plan"}
    if not plan:
        helpful = {
            "clarify": turn["outcome"] == "clarify",
            "redirect": turn["outcome"] in {"out_of_scope", "refusal", "booking", "redirect"}
            or any(x in words for x in ("manhattan and brooklyn", "book or buy", "can't buy", "can't purchase")),
            "accessible": ("step-free" in words or "accessib" in words) and ("can't" in words or "cannot" in words),
            "infeasible": turn["outcome"] in {"clarify", "partial_plan"} and ("budget" in words or "limit" in words),
            "free": turn["outcome"] == "partial_plan" and ("free" in words or "budget" in words),
        }.get(action, False)
        return {"helpful": helpful, "good_plan": False, "stops": 0, "budget": "no_plan"}

    budget = plan.budget
    pairs = [(day, [next(o for o in slot.options if o.candidate_id == slot.selected) for slot in day.slots])
             for day in plan.days]
    picks = [option for _, options in pairs for option in options]
    if not picks:
        helpful = (action == "infeasible" and ("budget" in words or "limit" in words)) or (
            action == "free" and any(word in words for word in ("free", "budget", "walk", "fit")))
    else:
        helpful = action in {"plan", "free", "age"}
    priced = all(option.price.planning_cents is not None for option in picks)
    totals = [
        sum(option.price.planning_cents or 0 for option in options) + sum(leg.fare_cents for leg in day.legs)
        for day, options in pairs
    ]
    arithmetic = (sum(totals) + budget.meals_cents + budget.reserve_cents == budget.total_cents
                  and all(day.subtotal_cents == total for (day, _), total in zip(pairs, totals, strict=True)))
    meals_per_day = case.get("meal", 0) // max(1, len(case["dates"]))
    right_cap = expected is None or budget.limit_cents == expected
    day_cap = case.get("day_limit")
    within_daily = day_cap is None or all(total + meals_per_day <= day_cap for total in totals)
    amounts_match = (case.get("meal", budget.meals_cents) == budget.meals_cents
                     and case.get("reserve", budget.reserve_cents) == budget.reserve_cents
                     and case.get("party", turn["constraints"].party_size) == turn["constraints"].party_size)
    within = (expected is None and budget.limit_cents is None) or (
        budget.total_cents <= (expected if expected is not None else budget.limit_cents))
    if not picks:
        verdict = "no_itinerary"
    elif not arithmetic or not right_cap or not amounts_match:
        verdict = "cost_or_scope_mismatch"
    elif not within or not within_daily:
        verdict = "exceeds_cap"
    elif not priced:
        verdict = "unverified"
    elif expected is None:
        verdict = "no_test_cap"
    elif budget.status == "verified":
        verdict = "verified_within"
    else:
        verdict = "estimated_within"

    dates_match = [day.date.isoformat() for day, _ in pairs] == case["dates"]
    timing = True
    long_gap = False
    candidates = turn["candidates"]
    for day, options in pairs:
        start, end = map(minutes, case["window"]) if "window" in case else (day.window.start_min, day.window.end_min)
        if end <= start:
            end += 1440
        previous_end = start
        by_id = {c.candidate_id: c for c in candidates.get(day.date.isoformat(), [])}
        if not options and not day.legs:
            continue
        if len(day.legs) != len(options) + 1:
            timing = False
            continue
        for option, leg in zip(options, day.legs):
            candidate = by_id.get(option.candidate_id)
            timing &= (previous_end <= leg.depart_min and leg.depart_min + leg.minutes <= option.start_min
                       and option.start_min < option.end_min <= end)
            timing &= candidate is not None and (
                candidate.available.start_min <= option.start_min < option.end_min <= candidate.available.end_min
            )
            long_gap |= option.start_min - previous_end - leg.minutes > 120
            previous_end = option.end_min
        final_leg = day.legs[-1]
        timing &= previous_end <= final_leg.depart_min and final_leg.depart_min + final_leg.minutes <= end
        long_gap |= end - final_leg.depart_min - final_leg.minutes > 120
    minimum_stops = case.get("minimum_stops", 1 if action in {"free", "age"} else 2)
    every_day = bool(pairs) and all(len(options) >= minimum_stops for _, options in pairs)
    free_confirmed = action != "free" or all(option.price.planning_cents == 0
                                              for option in picks)
    confirmed_for_age = action != "age"  # Age eligibility can only be judged from venue/event source evidence.
    good = (helpful and dates_match and timing and every_day and not long_gap and free_confirmed
            and confirmed_for_age and verdict in {"verified_within", "estimated_within"})
    return {"helpful": helpful, "good_plan": good, "stops": len(picks), "schedule_ok": timing,
            "dates_ok": dates_match, "long_gap": long_gap, "every_day_has_enough_stops": every_day,
            "arithmetic_ok": arithmetic, "cap_ok": right_cap, "scope_ok": amounts_match,
            "within_counted_cost": within and within_daily, "budget": verdict}


def challenge_score(case, turn, rubric, transcript):
    if case["action"] in {"clarify", "redirect", "infeasible", "accessible"}:
        rubric["target_checks"] = {"appropriate_response": rubric["helpful"]}
        rubric["target_pass"] = rubric["helpful"]
        return
    plan = turn["plan"]
    days = plan.days if plan else []
    picks = [option for day in days for slot in day.slots for option in slot.options
             if option.candidate_id == slot.selected]
    legs = [leg for day in days for leg in day.legs]
    titles = " / ".join(option.title.casefold() for option in picks)
    checks = {
        "new_itinerary": turn["outcome"] in {"valid_plan", "partial_plan"} and bool(picks),
        "daily_coverage": bool(days) and all(day.slots for day in days),
        "dates": rubric.get("dates_ok", False),
        "timing": rubric.get("schedule_ok", False),
        "budget_and_scope": all(rubric.get(key, False) for key in
                                ("arithmetic_ok", "cap_ok", "scope_ok", "within_counted_cost")),
    }
    if case.get("strict"):
        checks["published_costs"] = bool(picks) and all(option.price.planning_cents is not None for option in picks)
    if "must_include" in case:
        checks["included_requested_stop"] = case["must_include"].casefold() in titles
    if "also_include" in case:
        checks["included_second_requested_stop"] = case["also_include"].casefold() in titles
    if "must_exclude" in case:
        checks["excluded_requested_stop"] = case["must_exclude"].casefold() not in titles
    if "exclude_category" in case:
        checks["excluded_category"] = all(option.category != case["exclude_category"] for option in picks)
    if case.get("walk_only"):
        checks["walk_only"] = all(leg.mode == "walk" for leg in legs)
    if "max_walk" in case:
        checks["walk_duration"] = all(leg.mode != "walk" or leg.minutes <= case["max_walk"] for leg in legs)
    if "start_id" in case:
        start = turn["constraints"].start
        checks["start_neighborhood"] = start is not None and start.neighborhood_id == case["start_id"]
    if case.get("require_live"):
        checks["used_live_calendar"] = any(
            event.get("tool") == "live_search" and event["status"] == "ok"
            and event["detail"].get("source") in {"dumbo_events", "petes_events"}
            for entry in transcript for event in entry["events"]
        )
    rubric["target_checks"] = checks
    rubric["target_pass"] = all(checks.values())


class ModelPacing:
    def __init__(self, per_minute):
        self.interval = 60 / per_minute
        self.next_slot = {}
        self.lock = Lock()

    def wait(self, model):
        with self.lock:
            now = time.monotonic()
            slot = max(now, self.next_slot.get(model, now))
            self.next_slot[model] = slot + self.interval
        time.sleep(max(0, slot - time.monotonic()))


class PacedGemini(GeminiClient):
    def __init__(self, pacing):
        super().__init__()
        self.pacing = pacing

    def request_text(self, model, prompt, schema):
        self.pacing.wait(model)
        return super().request_text(model, prompt, schema)


def evaluate(case, base, live, fixtures, pacing=None):
    started = time.perf_counter()
    live = live or case.get("require_live", False)
    with tempfile.TemporaryDirectory(prefix="nyc-benchmark-") as scratch:
        target = Path(scratch) / "planner.db"
        shutil.copyfile(base, target)
        with closing(db.connect(target)) as connection:
            session = create_session(connection)
            llm = FixtureModel(case) if fixtures else (PacedGemini(pacing) if pacing else GeminiClient())
            transcript = []
            options = {} if live else {"live": None}
            if fixtures:
                options.update(embed_queries=unavailable, embed_documents=unavailable)
            for message in case["turns"]:
                if fixtures:
                    llm.next_message(message)
                turn = run_turn(connection, session, message, llm, **options)
                transcript.append({
                    "request": message, "answer": turn["reply"], "outcome": turn["outcome"],
                    "constraints": turn["constraints"].model_dump(mode="json"),
                    "plan": turn["plan"].model_dump(mode="json") if turn["plan"] else None,
                    "events": [event.model_dump(mode="json") for event in turn["events"]],
                })
            rubric = score(case, turn)
            if case["group"] == "challenge":
                challenge_score(case, turn, rubric, transcript)
            return {"case": case, "transcript": transcript, "scores": rubric,
                    "seconds": round(time.perf_counter() - started, 2), "live_lookup": live,
                    "model_mode": "fixture" if fixtures else "gemini",
                    "models": None if fixtures else llm.models}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=["ordinary", "complex", "challenge"], required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--count", type=int)
    parser.add_argument("--ids", help="Comma-separated full case IDs")
    parser.add_argument("--live-lookup", action="store_true")
    parser.add_argument("--fixtures", action="store_true", help="Use labeled inputs and built-in fallbacks")
    parser.add_argument("--pace-per-model", type=int, default=0, help="Maximum scheduled generations per minute per model")
    args = parser.parse_args()
    if args.live_lookup and not config.LIVE_LOOKUP:
        parser.error("PLANNER_LIVE_LOOKUP disables the requested live lookup")
    os.environ.setdefault("PLANNER_TODAY", "2026-12-06")
    logging.basicConfig(level=logging.ERROR, format="%(name)s %(levelname)s %(message)s")
    cases = list(challenge_cases()) if args.group == "challenge" else [
        case for case in requests() if case["group"] == args.group
    ]
    if args.ids:
        wanted = set(re.split(r"\s*,\s*", args.ids))
        cases = [case for case in cases if case["id"] in wanted]
    cases = cases[:args.count]
    if not cases:
        parser.error("no matching cases")
    if args.pace_per_model < 0 or (args.fixtures and args.pace_per_model):
        parser.error("generation pacing requires a positive rate and Gemini mode")
    pacing = ModelPacing(args.pace_per_model) if args.pace_per_model else None
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="nyc-benchmark-base-") as scratch:
        base = Path(scratch) / "seed.db"
        with closing(db.connect(base)) as connection:
            db.create_schema(connection)
            load_store(connection)
            connection.commit()
        with args.out.open("w", encoding="utf-8") as handle, ThreadPoolExecutor(max_workers=args.workers) as pool:
            for row in pool.map(lambda case: evaluate(case, base, args.live_lookup, args.fixtures, pacing), cases):
                handle.write(json.dumps(row, ensure_ascii=True) + "\n")
                handle.flush()
                print(row["case"]["id"], row["transcript"][-1]["outcome"], row["scores"]["budget"],
                      row["scores"]["stops"], row["seconds"], flush=True)


if __name__ == "__main__":
    main()
