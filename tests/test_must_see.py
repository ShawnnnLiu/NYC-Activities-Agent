import datetime
import json

import pytest

from planner.memory.session import create_session
from planner.orchestrator.absences import Absence, absence_sentence
from planner.orchestrator.nodes import retrieve_and_price
from planner.orchestrator.turn import run_turn
from tests.planner_store import (
    PLAN_GUARD,
    SATURDAY,
    TODAY,
    FakeModel,
    add_event,
    no_embedding,
    patch,
    seeded_store,
    selection,
)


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


def planned_titles(plan):
    titles = []
    for day in plan.days:
        for slot in day.slots:
            for option in slot.options:
                if option.candidate_id == slot.selected:
                    titles.append(option.title)
    return titles


def add_museum(connection, title, price_cents, neighborhood_id="mn-05", category="museum", date=SATURDAY, start_min=600, end_min=1020):
    return add_event(connection, title, category, neighborhood_id, start_min, end_min, drop_in=True, price_cents=price_cents, date=date)


def test_moma_as_a_must_see_plans_moma_and_not_momath(store):
    connection, store_ids = store
    add_museum(connection, "The Museum of Modern Art (MoMA)", 2500)
    add_museum(connection, "National Museum of Mathematics (MoMath)", 2000, category="family")
    connection.commit()
    model = model_for(store_ids, ConstraintsPatch=patch(must_do=["MoMA"]))
    plan = run_turn(connection, create_session(connection), "Saturday, I have to go to MoMA", model, no_embedding, live=None)["plan"]
    titles = planned_titles(plan)
    assert "The Museum of Modern Art (MoMA)" in titles
    assert "National Museum of Mathematics (MoMath)" not in titles


def test_the_met_as_a_must_see_plans_the_metropolitan_and_not_the_cloisters(store):
    connection, store_ids = store
    add_museum(connection, "The Metropolitan Museum of Art", 3000, neighborhood_id="mn-07")
    add_museum(connection, "The Met Cloisters", 3000, neighborhood_id="mn-07")
    connection.commit()
    model = model_for(store_ids, ConstraintsPatch=patch(must_do=["the Met"], budget_usd=200))
    plan = run_turn(connection, create_session(connection), "Saturday, we must see the Met", model, no_embedding, live=None)["plan"]
    titles = planned_titles(plan)
    assert "The Metropolitan Museum of Art" in titles
    assert "The Met Cloisters" not in titles


def test_a_must_see_ranked_past_the_search_limit_still_reaches_the_plan(store, monkeypatch):
    connection, store_ids = store
    add_museum(connection, "Free Museum One", 0)
    add_museum(connection, "Free Museum Two", 0)
    add_museum(connection, "Whitney Museum of American Art", 3000, neighborhood_id="mn-02")
    connection.commit()
    monkeypatch.setattr(retrieve_and_price, "SEARCH_LIMIT", 4)
    model = model_for(store_ids, ConstraintsPatch=patch(must_do=["the Whitney"]))
    result = run_turn(connection, create_session(connection), "Saturday, I must see the Whitney", model, no_embedding, live=None)
    candidate_titles = []
    for candidate in result["candidates"][SATURDAY]:
        candidate_titles.append(candidate.title)
    assert "Whitney Museum of American Art" in candidate_titles
    assert "Whitney Museum of American Art" in planned_titles(result["plan"])


def must_see_turn(connection, store_ids, must_do, **budget):
    values = {"must_do": must_do, "party_size": 2, "budget_usd": 40, "budget_per_person": False}
    values.update(budget)
    model = model_for(store_ids, ConstraintsPatch=patch(**values))
    result = run_turn(connection, create_session(connection), "Saturday for two, we must see " + must_do[0], model, no_embedding, live=None)
    return result, model


def notes_passed(model):
    for line in model.last_prompt("ReplyText").splitlines():
        if line.startswith("Notes to pass on:"):
            return line
    return ""


def test_a_must_see_is_not_taken_for_a_free_place_with_a_shorter_name(store):
    connection, store_ids = store
    add_museum(connection, "9/11 Memorial Museum", 3600, neighborhood_id="mn-02")
    add_museum(connection, "9/11 Memorial", 0, neighborhood_id="mn-02", category="outdoors")
    connection.commit()
    result, model = must_see_turn(connection, store_ids, ["the 9/11 Memorial Museum"], budget_usd=50)
    assert "9/11 Memorial Museum" not in planned_titles(result["plan"])
    assert "9/11 Memorial Museum costs $72 for 2 people, more than your $50 budget." in notes_passed(model)


def add_rink(connection, title, price_cents, tags):
    event_id = add_museum(connection, title, price_cents, category="outdoors")
    connection.execute("UPDATE events SET tags = ? WHERE id = ?", (json.dumps(tags), int(event_id.split(":")[1])))
    return event_id


def test_a_must_do_activity_is_met_by_any_listing_that_offers_it(store):
    connection, store_ids = store
    add_rink(connection, "Wollman Rink", 5200, ["ice", "skating", "rink"])
    add_rink(connection, "The Rink at Bryant Park", 1800, ["ice", "rink", "skates"])
    connection.commit()
    values = {"must_do": ["ice skating"], "budget_usd": 30, "budget_per_person": False}
    model = model_for(store_ids, ConstraintsPatch=patch(**values))
    result = run_turn(connection, create_session(connection), "Saturday, I must go ice skating", model, no_embedding, live=None)
    assert "The Rink at Bryant Park" in planned_titles(result["plan"])
    assert "Wollman Rink" not in notes_passed(model)


def test_a_must_see_over_the_budget_is_explained_with_its_price(store):
    connection, store_ids = store
    add_museum(connection, "The Metropolitan Museum of Art", 3000, neighborhood_id="mn-07")
    connection.commit()
    result, model = must_see_turn(connection, store_ids, ["the Met"])
    expected = "The Metropolitan Museum of Art costs $60 for 2 people, more than your $40 budget."
    assert "The Metropolitan Museum of Art" not in planned_titles(result["plan"])
    assert expected in notes_passed(model)
    assert expected in result["reply"]


def test_a_must_see_that_fits_the_budget_only_without_fares_says_so(store):
    connection, store_ids = store
    add_museum(connection, "The Metropolitan Museum of Art", 3000, neighborhood_id="mn-07")
    connection.commit()
    result, model = must_see_turn(connection, store_ids, ["the Met"], budget_usd=70)
    expected = "The Metropolitan Museum of Art costs $60 for 2 people, and with $12 of fares there and back that comes to $72, more than your $70 budget."
    assert "The Metropolitan Museum of Art" not in planned_titles(result["plan"])
    assert expected in notes_passed(model)


def test_a_must_see_that_fits_with_its_fares_is_planned_without_a_note(store):
    connection, store_ids = store
    add_museum(connection, "The Metropolitan Museum of Art", 3000, neighborhood_id="mn-07")
    connection.commit()
    result, model = must_see_turn(connection, store_ids, ["the Met"], budget_usd=80)
    assert "The Metropolitan Museum of Art" in planned_titles(result["plan"])
    assert "Metropolitan" not in notes_passed(model)


@pytest.mark.parametrize(
    ("must_do", "expected"),
    [
        ("the Frick", "I couldn't find the Frick in the listings I have, so it isn't in the plan."),
        ("the late show", "Late Show isn't scheduled on Sat, Dec 5."),
        ("the midnight tour", "Midnight Tour doesn't fit your free hours on Sat, Dec 5."),
    ],
)
def test_a_must_see_that_cannot_be_planned_gets_its_reason(store, must_do, expected):
    connection, store_ids = store
    add_event(connection, "Midnight Tour", "tour_talk", "mn-05", 1380, 1430)
    connection.commit()
    result, model = must_see_turn(connection, store_ids, [must_do])
    assert expected in notes_passed(model)
    assert expected in result["reply"]


def test_a_reply_that_repeats_the_must_see_price_is_accepted(store):
    connection, store_ids = store
    add_museum(connection, "The Metropolitan Museum of Art", 3000, neighborhood_id="mn-07")
    connection.commit()
    honest = {"reply": "The Metropolitan Museum of Art comes to $72 for the two of you with $12 of fares, which is past your $70 budget."}
    model = model_for(store_ids, ConstraintsPatch=patch(must_do=["the Met"], party_size=2, budget_usd=70, budget_per_person=False), ReplyText=honest)
    result = run_turn(connection, create_session(connection), "Saturday for two, we must see the Met", model, no_embedding, live=None)
    assert model.count("ReplyText") == 1
    assert result["reply"] == honest["reply"] + " Tap any choice in the panel to switch it."


def test_a_must_see_the_model_picked_and_lost_is_explained_once(store):
    connection, store_ids = store
    met = add_museum(connection, "The Metropolitan Museum of Art", 3000, neighborhood_id="mn-07")
    connection.commit()
    slots = [{"pick": met, "alternatives": [store_ids["gallery_talk"]]}, {"pick": store_ids["evening_comedy"], "alternatives": []}]
    values = {"must_do": ["the Met"], "party_size": 2, "budget_usd": 70, "budget_per_person": False}
    model = model_for(store_ids, ConstraintsPatch=patch(**values), SelectionResult={"reason": "The Met first.", "slots": slots})
    result = run_turn(connection, create_session(connection), "Saturday for two, we must see the Met", model, no_embedding, live=None)
    assert "The Metropolitan Museum of Art" not in planned_titles(result["plan"])
    assert notes_passed(model).count("The Metropolitan Museum of Art costs") == 1


def test_a_must_see_on_a_day_where_nothing_fits_is_still_explained(store):
    connection, store_ids = store
    add_museum(connection, "Pricey Museum", 2000, date="2026-12-06")
    connection.commit()
    dates = [{"iso": "2026-12-06", "weekday": "sunday", "phrase": "Sunday"}]
    values = {"dates": dates, "must_do": ["Pricey Museum"], "party_size": 2, "budget_usd": 30, "budget_per_person": False}
    model = model_for(store_ids, ConstraintsPatch=patch(**values))
    result = run_turn(connection, create_session(connection), "Sunday for two, we must see Pricey Museum", model, no_embedding, live=None)
    assert result["plan"].days[0].slots == []
    assert "Pricey Museum costs $40 for 2 people, more than your $30 budget." in result["reply"]


def test_a_free_stop_kept_out_by_its_fares_is_called_free():
    saturday = datetime.date(2026, 12, 5)
    free = Absence("fares", "The Drawing Center", [saturday], price_cents=0, cost_cents=1200, money_cents=600)
    assert absence_sentence(free, 2, 6000) == "The Drawing Center is free, but the $12 of fares there and back are more than the $6 your budget leaves for Sat, Dec 5."
    unpriced = Absence("fares", "Holiday Nostalgia Train", [saturday], price_cents=None, cost_cents=600, money_cents=500)
    assert absence_sentence(unpriced, 1, 500) == "Holiday Nostalgia Train has no published price, and the $6 of fares there and back alone are more than your $5 budget."
