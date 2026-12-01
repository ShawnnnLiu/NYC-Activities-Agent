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
    eligibility = ["student"] if "student" in message else None
    return run_turn(connection, session_id, message, model_for(ids, eligibility=eligibility), embed_each)
