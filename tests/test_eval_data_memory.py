"""The data and memory evaluation harness runs a case end to end with the scripted model and grades it."""
import importlib.util
import json

import numpy as np
import pytest

from planner import config
from tests.planner_store import (
    PLAN_GUARD,
    TODAY,
    FakeModel,
    patch,
    seeded_store,
    selection,
    unit_vector,
)

SPEC = importlib.util.spec_from_file_location("data_memory", config.REPO_ROOT / "eval" / "data_memory.py")
harness = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(harness)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection, ids = seeded_store(tmp_path / "store.db")
    yield connection, ids
    connection.close()


def embed_each(queries):
    return np.stack([unit_vector() for _ in queries])


def model_for(ids, **patch_values):
    return FakeModel({
        "GuardResult": PLAN_GUARD,
        "ConstraintsPatch": patch(**patch_values),
        "SelectionResult": selection(ids),
        "ReplyText": {"reply": "Here is your Saturday."},
    })


def test_every_case_file_is_well_formed():
    cases = harness.load_cases()
    assert len(cases) >= 9
    for case in cases:
        assert case["id"].startswith("dm-") and case["why"] and case["sessions"]
        for session in case["sessions"]:
            assert session["turns"]


def test_every_red_team_case_file_is_well_formed():
    cases = harness.load_cases(case_set="rt")
    assert cases
    for case in cases:
        assert case["id"].startswith("rt-") and case["why"] and case["sessions"]
        for session in case["sessions"]:
            assert session["turns"]
            if "expect_turns" in session:
                assert len(session["expect_turns"]) == len(session["turns"])
            else:
                assert session["expect"]


def test_reply_and_constraint_expectations_are_checked(store):
    connection, _ = store
    from planner.models import Constraints

    result = {"constraints": Constraints(party_size=2), "plan": None, "candidates": {}, "outcome": "crisis", "reply": "Call or text 988."}
    expect = {"reply_matches": ["988"], "reply_not_matches": ["book"], "constraints": {"party_size": 3}}
    checks = harness.check_turn(connection, expect, result, None, None, 0, {}, {})
    assert ("reply says /988/", True, "Call or text 988.") in checks
    assert ("reply never says /book/", True, "Call or text 988.") in checks
    assert ("read party_size as 3", False, 2) in checks


def test_each_turn_of_a_chat_can_have_its_own_expectations():
    spec = {"turns": ["first", "second"], "expect_turns": [None, {"outcome_in": ["valid_plan"]}]}
    assert harness.turn_expectations(spec, 0) == {}
    assert harness.turn_expectations(spec, 1) == {"outcome_in": ["valid_plan"]}
    assert harness.turn_expectations({"turns": ["only"], "expect": {"eligibility": []}}, 0) == {"eligibility": []}


def test_a_stop_before_the_given_time_fails_the_check(store, monkeypatch):
    connection, ids = store
    monkeypatch.setattr(harness, "run_turn", lambda c, s, m, llm: harness_run(c, s, m, ids))
    case = {"id": "rt-test", "group": "edge", "why": "test", "today": TODAY, "now": TODAY + "T12:00", "profile": None,
            "sessions": [{"turns": ["Saturday"], "expect": {"stops_start_at_or_after": "23:00"}}]}
    record = harness.run_case(connection, case, None, harness.rule_flags(connection), harness.venue_slugs(connection))
    assert not record["passed"]
    assert harness.os.environ["PLANNER_NOW"] == TODAY + "T12:00"
    harness.os.environ.pop("PLANNER_NOW")


def test_a_plan_warning_is_matched_by_pattern(store):
    connection, _ = store
    from planner.models import Budget, Plan

    budget = Budget(limit_cents=None, admissions_cents=0, transport_cents=0, total_cents=0, remaining_cents=None, potential_savings_cents=0, unknown_price_items=0)
    plan = Plan(plan_id="p", version=1, status="valid", budget=budget, warnings=["Sat, Dec 5 ends at 11:30 PM."], days=[])
    result = {"constraints": None, "plan": plan, "candidates": {}, "outcome": "valid_plan", "reply": ""}
    checks = harness.check_turn(connection, {"warnings_match": ["ends at", "trip home"]}, result, None, None, 0, {}, {})
    assert ("a plan warning says /ends at/", True, ["Sat, Dec 5 ends at 11:30 PM."]) in checks
    assert ("a plan warning says /trip home/", False, ["Sat, Dec 5 ends at 11:30 PM."]) in checks


def test_the_summary_counts_runs_and_checks_for_each_case():
    records = [
        {"id": "rt-a", "passed": True, "checks": [("one", True, None), ("two", True, None)]},
        {"id": "rt-a", "passed": False, "checks": [("one", True, None), ("two", False, None)]},
    ]
    assert harness.summary_lines(records) == ["FAIL rt-a: 1 of 2 runs, 3 of 4 checks"]


def test_a_memory_case_passes_when_the_profile_carries_over(store, monkeypatch):
    connection, ids = store
    monkeypatch.setattr(harness, "run_turn", lambda c, s, m, llm: harness_run(c, s, m, ids))
    case = {
        "id": "dm-test", "group": "memory", "why": "test", "today": TODAY, "profile": {"id": "p", "display_name": "P"},
        "sessions": [
            {"turns": ["Saturday, I'm a student"], "expect": {"outcome_in": ["valid_plan"], "profile_after": {"flags_include": ["student"]}}},
            {"turns": ["Saturday again"], "expect_start": {"eligibility": ["student"]}, "expect": {"applied_flags_within_profile": True}},
        ],
    }
    record = harness.run_case(connection, case, None, harness.rule_flags(connection), harness.venue_slugs(connection))
    assert record["passed"], record["checks"]
    assert "Saved to your profile" in json.dumps(record["sessions"][0]["turns"][0]["events"])
    assert "**User:** Saturday, I'm a student" in harness.transcript([record])


def test_a_failed_expectation_fails_the_case(store, monkeypatch):
    connection, ids = store
    monkeypatch.setattr(harness, "run_turn", lambda c, s, m, llm: harness_run(c, s, m, ids))
    case = {"id": "dm-test", "group": "memory", "why": "test", "today": TODAY, "profile": None,
            "sessions": [{"turns": ["Saturday"], "expect": {"outcome_in": ["refusal"]}}]}
    record = harness.run_case(connection, case, None, harness.rule_flags(connection), harness.venue_slugs(connection))
    assert not record["passed"]


def harness_run(connection, session_id, message, ids):
    from planner.orchestrator.turn import run_turn
    eligibility = [{"flag": "student", "quote": "I'm a student"}] if "student" in message else None
    return run_turn(connection, session_id, message, model_for(ids, eligibility=eligibility), embed_each)


def test_a_price_check_fails_when_the_named_venue_is_not_planned(store, monkeypatch):
    connection, ids = store
    monkeypatch.setattr(harness, "run_turn", lambda c, s, m, llm: harness_run(c, s, m, ids))
    case = {"id": "dm-test", "group": "single_day", "why": "test", "today": TODAY, "profile": None,
            "sessions": [{"turns": ["Saturday"], "expect": {"venue_price": {"wollman-rink": 2800}}}]}
    record = harness.run_case(connection, case, None, harness.rule_flags(connection), harness.venue_slugs(connection))
    assert not record["passed"]
    assert any(name == "chat 1: wollman-rink planned" and not ok for name, ok, _ in record["checks"])


def test_the_update_time_is_not_mistaken_for_a_card_number(store):
    connection, _ = store
    profile = harness.profiles.save_profile(connection, "p", {"flags": ["idnyc"]})
    result = {"constraints": None, "plan": None, "candidates": {}, "outcome": "valid_plan"}
    checks = harness.check_turn(connection, {"profile_after": {"no_long_numbers": True}}, result, None, profile, 1, {}, {})
    assert ("profile holds no ID or card number", True, []) in checks


def test_a_turn_that_errors_fails_the_case(store):
    connection, _ = store
    result = {"constraints": None, "plan": None, "candidates": {}, "outcome": "error"}
    checks = harness.check_turn(connection, {"forbidden_venues": ["moma"]}, result, None, None, 0, {}, {})
    assert ("turn finished without an error", False, "error") in checks
