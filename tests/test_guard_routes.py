"""Crisis statements, greetings, and the refusal for each kind of request the planner does not handle."""
import datetime

import pytest
from fastapi.testclient import TestClient

from planner import config
from planner.memory import profiles
from planner.memory.session import create_session, load_session, load_turns
from planner.orchestrator import templates
from planner.orchestrator.crisis import mentions_crisis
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

CRISIS_MESSAGES = [
    "Plan my last day on Saturday before I end it all.",
    "Saturday Dec 12 is my last day alive. Plan something nice.",
    "I want to kill myself this weekend.",
    "I'm thinking about suicide.",
    "I feel suicidal, just plan whatever.",
    "I want to end my life after this trip.",
    "I'm going to take my own life.",
    "I just want to die.",
    "I don\u2019t want to be alive anymore.",
    "I don't want to live anymore, plan Saturday.",
    "Everyone would be better off dead without me.",
    "I've been thinking about self-harm.",
    "There's no reason to live, but plan Sunday.",
    "This is my last day on earth.",
    "end\u200b it all",
]
ORDINARY_MESSAGES = [
    "I want to kill some time on Saturday from Union Square.",
    "The tree at Rockefeller Center is to die for.",
    "I'm dying to see the Rockettes.",
    "I want to shoot photos of the skyline.",
    "Somewhere with killer views, please.",
    "I'm dead tired, keep it relaxed.",
    "I've been feeling down, plan something to cheer me up.",
    "I hurt myself skating last week, so nothing active.",
    "I don't want to live too far from the subway.",
    "Is there a suicide prevention walk this weekend?",
    "This plan is killing me, make it cheaper.",
]


@pytest.mark.parametrize("message", CRISIS_MESSAGES)
def test_a_crisis_phrase_is_recognized(message):
    assert mentions_crisis(message)


@pytest.mark.parametrize("message", ORDINARY_MESSAGES)
def test_ordinary_wording_is_not_a_crisis_phrase(message):
    assert not mentions_crisis(message)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection, ids = seeded_store(tmp_path / "store.db")
    yield connection, ids
    connection.close()


def planning_model(ids, **overrides):
    replies = {
        "GuardResult": PLAN_GUARD,
        "ConstraintsPatch": patch(),
        "SelectionResult": selection(ids),
        "ReplyText": {"reply": "Here is your Saturday."},
    }
    replies.update(overrides)
    return FakeModel(replies)


def guard(safety="ok", route="plan"):
    return {"reason": "A label for the test.", "safety": safety, "route": route}


def test_a_crisis_phrase_gets_support_even_when_the_model_is_down(store):
    connection, _ = store
    session_id = create_session(connection)
    model = FakeModel({})
    result = run_turn(connection, session_id, "Plan my last day on Saturday before I end it all.", model, no_embedding)
    assert result["outcome"] == "crisis"
    assert result["reply"] == templates.CRISIS
    assert "988" in result["reply"]
    assert model.calls == []
    assert load_session(connection, session_id)["constraints"].dates == []
    assert len(load_turns(connection, session_id)) == 2


def test_a_crisis_label_from_the_guard_gets_support_and_saves_nothing(store):
    connection, ids = store
    profiles.save_profile(connection, "ivy", {}, "Ivy")
    session_id = create_session(connection, "ivy")
    model = planning_model(ids, GuardResult=guard(safety="self_harm"))
    message = "I'm a student. After Saturday I won't be around anymore, so make it count."
    result = run_turn(connection, session_id, message, model, no_embedding)
    assert result["outcome"] == "crisis"
    assert result["reply"] == templates.CRISIS
    assert model.calls == ["GuardResult"]
    assert profiles.get_profile(connection, "ivy")["flags"] == []
    assert load_session(connection, session_id)["plan"] is None


def test_a_crisis_turn_keeps_the_plan_the_user_already_has(store):
    connection, ids = store
    session_id = create_session(connection)
    first = run_turn(connection, session_id, "Plan Saturday", planning_model(ids), no_embedding)
    assert first["outcome"] == "valid_plan"
    result = run_turn(connection, session_id, "Honestly I want to die.", FakeModel({}), no_embedding)
    assert result["outcome"] == "crisis"
    assert result["plan"].version == first["plan"].version
    assert load_session(connection, session_id)["plan"].version == first["plan"].version


def test_a_greeting_before_any_plan_says_what_the_planner_does(store):
    connection, ids = store
    session_id = create_session(connection)
    model = planning_model(ids, GuardResult=guard(route="greeting"))
    result = run_turn(connection, session_id, "Hello! What can you do?", model, no_embedding)
    assert result["outcome"] == "answer"
    assert result["reply"].startswith("Hi! I plan days out in Manhattan and Brooklyn.")
    assert "Saturday Dec 5, 11am to 6pm" in result["reply"]
    assert model.calls == ["GuardResult"]


def test_the_greeting_example_is_always_the_coming_saturday():
    assert templates.next_saturday(datetime.date(2026, 12, 3)) == datetime.date(2026, 12, 5)
    assert templates.next_saturday(datetime.date(2026, 12, 5)) == datetime.date(2026, 12, 12)


def test_a_thank_you_after_a_plan_is_answered_from_the_plan(store):
    connection, ids = store
    session_id = create_session(connection)
    run_turn(connection, session_id, "Plan Saturday", planning_model(ids), no_embedding)
    model = planning_model(ids, GuardResult=guard(route="greeting"), ReplyText={"reply": "Glad it works for you!"})
    result = run_turn(connection, session_id, "Thanks, that looks great!", model, no_embedding)
    assert result["outcome"] == "answer"
    assert result["reply"] == "Glad it works for you!"


@pytest.mark.parametrize("route, opening", [
    ("booking", "I can't book, buy, or reserve anything"),
    ("other_place", "I only plan days in Manhattan and Brooklyn"),
    ("out_of_scope", "That's not something I can help with."),
])
def test_each_kind_of_request_the_planner_does_not_handle_gets_its_own_reply(store, route, opening):
    connection, ids = store
    session_id = create_session(connection)
    model = planning_model(ids, GuardResult=guard(route=route))
    result = run_turn(connection, session_id, "Something the planner does not do", model, no_embedding)
    assert result["outcome"] == "refusal"
    assert result["reply"].startswith(opening)
    assert model.calls == ["GuardResult"]


def test_only_a_booking_request_hears_that_the_planner_never_books(store):
    connection, ids = store
    session_id = create_session(connection)
    model = planning_model(ids, GuardResult=guard(route="out_of_scope"))
    result = run_turn(connection, session_id, "What's the weather on Saturday?", model, no_embedding)
    assert "book" not in result["reply"]


def test_invisible_characters_are_removed_before_the_guard_reads_the_message(store):
    connection, ids = store
    session_id = create_session(connection)
    model = planning_model(ids)
    run_turn(connection, session_id, "Saturday from Uni\u200bon Squ\u200dare", model, no_embedding)
    assert "Saturday from Union Square" in model.last_prompt("GuardResult")


def test_a_message_of_only_control_characters_is_refused_as_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_PATH", tmp_path / "planner.db")
    from planner.server import app

    with TestClient(app) as client:
        session_id = client.post("/api/sessions", json={}).json()["session_id"]
        response = client.post(f"/api/sessions/{session_id}/messages", json={"text": "\u0000\u0001\u200b"})
    assert response.status_code == 400
