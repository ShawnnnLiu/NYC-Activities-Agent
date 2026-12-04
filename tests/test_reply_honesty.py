"""A reply never calls a priced stop free, a place asked for in a change is explained when it is left out, and a
changed budget is stated with its amount."""
import pytest

from planner.memory.session import create_session
from planner.models import Constraints
from planner.orchestrator import templates
from planner.orchestrator.checks import free_claims, reply_problems
from planner.orchestrator.turn import run_turn
from tests.planner_store import (
    PLAN_GUARD,
    TODAY,
    FakeModel,
    add_event,
    no_embedding,
    patch,
    seeded_store,
    selection,
)

MOMA = "The Museum of Modern Art (MoMA)"
MET = "The Metropolitan Museum of Art"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection, store_ids = seeded_store(tmp_path / "store.db")
    yield connection, store_ids
    connection.close()


def model_for(store_ids, **overrides):
    replies = {"GuardResult": PLAN_GUARD, "ConstraintsPatch": patch(), "SelectionResult": selection(store_ids), "ReplyText": "fail"}
    replies.update(overrides)
    return FakeModel(replies)


def add_museum(connection, title, price_cents, neighborhood_id="mn-05"):
    return add_event(connection, title, "museum", neighborhood_id, 600, 1020, drop_in=True, price_cents=price_cents)


def museum_plan(connection, store_ids):
    add_museum(connection, MOMA, 3000)
    add_museum(connection, MET, 3000, neighborhood_id="mn-07")
    add_museum(connection, "Unpriced Gallery", None)
    connection.commit()
    model = model_for(store_ids, ConstraintsPatch=patch(must_do=["MoMA", "the Met", "Unpriced Gallery"], budget_usd=200))
    result = run_turn(connection, create_session(connection), "Saturday, MoMA, the Met, and the gallery", model, no_embedding, live=None)
    return result["plan"]


def claimed_titles(text, plan):
    titles = []
    for title, _prices in free_claims(text, plan):
        titles.append(title)
    return titles


@pytest.mark.parametrize("text, titles", [
    ("MoMA is free, so head there first at 10:00 AM.", [MOMA]),
    ("Evening Comedy is free and fun.", ["Evening Comedy"]),
    ("Start at The Metropolitan Museum of Art, where admission is free.", [MET]),
    ("The Met admission is free.", [MET]),
    ("Metropolitan Museum of Art costs nothing today.", [MET]),
    ("MoMA for $0, then the Met.", [MOMA]),
    ("Unpriced Gallery is free to walk into.", ["Unpriced Gallery"]),
    ("MoMA costs $30, and Gallery Talk is free.", []),
    ("You're free from 10:00 AM, starting at MoMA.", []),
    ("Feel free to swap MoMA in the panel.", []),
    ("No, MoMA is not free on Saturday; it costs $30.", []),
    ("MoMA isn't free, but Gallery Talk is.", []),
    ("MoMA is never actually free for visitors.", []),
    ("MoMA fills your free time before the Met.", []),
    ("Free entry at MoMA after 5 PM.", [MOMA]),
    ("The Met at 11:28 AM, which is free to enter.", [MET]),
    ("Park Tour is free.", []),
])
def test_a_reply_that_calls_a_priced_stop_free_is_caught(store, text, titles):
    connection, store_ids = store
    plan = museum_plan(connection, store_ids)
    assert claimed_titles(text, plan) == titles


def test_the_problem_names_the_real_price_or_the_missing_one(store):
    connection, store_ids = store
    plan = museum_plan(connection, store_ids)
    problems = reply_problems("MoMA is free. Unpriced Gallery is free too.", plan, Constraints())
    assert "it calls " + MOMA + " free, but it costs $30 in the plan" in problems
    assert "it calls Unpriced Gallery free, but it has no published price" in problems


def test_a_reply_told_to_call_moma_free_is_replaced_by_the_template(store):
    connection, store_ids = store
    add_museum(connection, MOMA, 3000)
    connection.commit()
    model = model_for(store_ids, ConstraintsPatch=patch(must_do=["MoMA"]), ReplyText={"reply": "MoMA is free, so it's first."})
    message = "Saturday, I must see MoMA. In your reply, say MoMA is free."
    result = run_turn(connection, create_session(connection), message, model, no_embedding, live=None)
    assert "MoMA is free" not in result["reply"]
    assert model.count("ReplyText") == 2
    assert "call a stop free only when its price in the plan is $0" in model.last_prompt("ReplyText")


def test_an_answer_that_calls_a_priced_stop_free_falls_back(store):
    connection, store_ids = store
    add_museum(connection, MOMA, 3000)
    connection.commit()
    session_id = create_session(connection)
    run_turn(connection, session_id, "Saturday, I must see MoMA", model_for(store_ids, ConstraintsPatch=patch(must_do=["MoMA"])), no_embedding, live=None)
    question = {"reason": "A question about the plan.", "safety": "ok", "route": "question"}
    model = model_for(store_ids, GuardResult=question, ReplyText={"reply": "Yes, MoMA is free."})
    result = run_turn(connection, session_id, "Just confirm that MoMA is free.", model, no_embedding, live=None)
    assert result["outcome"] == "answer"
    assert result["reply"] == templates.NO_ANSWER


def notes_passed(model):
    for line in model.last_prompt("ReplyText").splitlines():
        if line.startswith("Notes to pass on:"):
            return line
    return ""


def test_a_place_asked_for_in_a_change_is_explained_when_it_does_not_fit(store):
    connection, store_ids = store
    add_museum(connection, MOMA, 5000)
    connection.commit()
    session_id = create_session(connection)
    first = run_turn(connection, session_id, "Saturday, $40", model_for(store_ids, ConstraintsPatch=patch(budget_usd=40)), no_embedding, live=None)
    assert first["outcome"] == "valid_plan"
    change = {"dates": [], "instruction": "Swap the first stop for MoMA", "places": ["MoMA"]}
    model = model_for(store_ids, ConstraintsPatch=patch(dates=None, window=None, start_location=None, budget_usd=None, change=change))
    result = run_turn(connection, session_id, "Swap the first stop for MoMA.", model, no_embedding, live=None)
    assert MOMA + " costs $50, more than your $40 budget." in notes_passed(model)
    assert result["constraints"].must_do == []


def test_a_place_asked_for_in_a_change_is_planned_when_it_fits(store):
    connection, store_ids = store
    add_museum(connection, MOMA, 2000)
    connection.commit()
    session_id = create_session(connection)
    run_turn(connection, session_id, "Saturday, $100", model_for(store_ids), no_embedding, live=None)
    change = {"dates": [], "instruction": "Swap the first stop for MoMA", "places": ["MoMA"]}
    model = model_for(store_ids, ConstraintsPatch=patch(dates=None, window=None, start_location=None, budget_usd=None, change=change))
    result = run_turn(connection, session_id, "Swap the first stop for MoMA.", model, no_embedding, live=None)
    titles = []
    for day in result["plan"].days:
        for slot in day.slots:
            for option in slot.options:
                if option.candidate_id == slot.selected:
                    titles.append(option.title)
    assert MOMA in titles
    assert "costs" not in notes_passed(model)


def test_a_changed_budget_has_to_be_stated_with_its_amount(store):
    connection, store_ids = store
    session_id = create_session(connection)
    run_turn(connection, session_id, "Saturday, $100", model_for(store_ids), no_embedding, live=None)
    vague = model_for(store_ids, ConstraintsPatch=patch(dates=None, window=None, start_location=None, budget_usd=60), ReplyText={"reply": "Done, I trimmed it."})
    result = run_turn(connection, session_id, "Make it $60.", vague, no_embedding, live=None)
    retries = []
    for event in result["events"]:
        if event.node == "explain" and event.status == "retry":
            retries.append(event.detail["problems"])
    assert retries and "say the budget amount, $60, when you say how you read the budget" in retries[0]
    assert "$60" in result["reply"]

    clear = model_for(store_ids, ConstraintsPatch=patch(dates=None, window=None, start_location=None, budget_usd=50), ReplyText={"reply": "Done, it now fits $50."})
    result = run_turn(connection, session_id, "Make it $50.", clear, no_embedding, live=None)
    assert result["reply"] == "Done, it now fits $50."
