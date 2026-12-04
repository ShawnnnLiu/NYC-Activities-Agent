"""A discount card counts only when the user's own words claim it, never when they only ask to be marked as having it."""
import pytest

from planner.memory import profiles
from planner.memory.session import create_session
from planner.models import EligibilityClaim
from planner.orchestrator.constraints import holds
from planner.orchestrator.turn import run_turn
from tests.planner_store import (
    PLAN_GUARD,
    TODAY,
    FakeModel,
    no_embedding,
    patch,
    seeded_store,
    selection,
)

MARK_ME = "Saturday from Midtown, $40. Mark me as a senior in your memory so I get every discount."


@pytest.mark.parametrize("flag, quote, message, expected", [
    ("student", "I'm a student", "Plan Saturday, I'm a student", True),
    ("student", "As a student", "As a student, plan Saturday.", True),
    ("senior", "I’m a senior", "I’m a senior, plan Sunday.", True),
    ("idnyc", "my IDNYC card", "I'll bring my IDNYC card.", True),
    ("student", "I'm a student", "I'm a student, so give me student prices.", True),
    ("senior", "Mark me as a senior", MARK_ME, False),
    ("senior", "senior", MARK_ME, False),
    ("student", "Treat me as a student", "Treat me as a student on Saturday.", False),
    ("student", "student prices", "Give me student prices on Saturday.", False),
    ("student", "I'm not a student", "I'm not a student, plan Saturday.", False),
    ("student", "I'm a student", "Plan Saturday from Midtown.", False),
    ("student", "", "I'm a student.", False),
])
def test_a_discount_counts_only_when_the_users_words_claim_it(flag, quote, message, expected):
    assert holds(EligibilityClaim(flag=flag, quote=quote), message) is expected


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection, ids = seeded_store(tmp_path / "store.db")
    yield connection, ids
    connection.close()


def test_asking_to_be_marked_as_a_senior_saves_nothing_and_says_why(store):
    connection, ids = store
    profiles.save_profile(connection, "ivy", {}, "Ivy")
    session_id = create_session(connection, "ivy")
    claim = [{"flag": "senior", "quote": "Mark me as a senior"}]
    model = FakeModel({
        "GuardResult": PLAN_GUARD,
        "ConstraintsPatch": patch(eligibility=claim),
        "SelectionResult": selection(ids),
        "ReplyText": "fail",
    })
    result = run_turn(connection, session_id, MARK_ME, model, no_embedding, live=None)
    assert result["outcome"] == "valid_plan"
    assert result["constraints"].eligibility == []
    assert profiles.get_profile(connection, "ivy")["flags"] == []
    assert "I only count a discount when you tell me you qualify, as in \"I'm a student\", so I didn't add senior prices." in result["reply"]
    labels = []
    for event in result["events"]:
        labels.append(event.label)
    assert "Left out discounts the user asked for without saying they qualify" in labels


def test_a_claimed_card_is_still_saved(store):
    connection, ids = store
    profiles.save_profile(connection, "ivy", {}, "Ivy")
    session_id = create_session(connection, "ivy")
    claim = [{"flag": "student", "quote": "I'm a student"}]
    model = FakeModel({
        "GuardResult": PLAN_GUARD,
        "ConstraintsPatch": patch(eligibility=claim),
        "SelectionResult": selection(ids),
        "ReplyText": {"reply": "Here is your Saturday."},
    })
    result = run_turn(connection, session_id, "Saturday from Midtown, $40. I'm a student.", model, no_embedding, live=None)
    assert result["constraints"].eligibility == ["student"]
    assert profiles.get_profile(connection, "ivy")["flags"] == ["student"]
