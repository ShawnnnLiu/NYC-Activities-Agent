import datetime

import pytest

from planner.memory.session import create_session
from planner.orchestrator.absences import Absence, interest_reason
from planner.orchestrator.matching import names_every_word
from planner.orchestrator.turn import run_turn
from tests.planner_store import (
    PLAN_GUARD,
    TODAY,
    FakeModel,
    add_event,
    no_embedding,
    patch,
    seeded_store,
    unit_vector,
)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection, store_ids = seeded_store(tmp_path / "store.db")
    yield connection, store_ids
    connection.close()


def picks(store_ids, names):
    slots = []
    for name in names:
        slots.append({"pick": store_ids[name], "alternatives": []})
    return {"reason": "A good day.", "slots": slots}


def first_plan(connection, store_ids, names, reply="fail", **budget):
    model = FakeModel({
        "GuardResult": PLAN_GUARD,
        "ConstraintsPatch": patch(**budget),
        "SelectionResult": picks(store_ids, names),
        "ReplyText": reply,
    })
    result = run_turn(connection, create_session(connection), "plan my Saturday", model, no_embedding, live=None)
    return result, model


NO_LIMIT = {"budget_usd": None, "budget_no_limit": True}


def latest_session(connection):
    return connection.execute("SELECT id FROM sessions ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()["id"]


def test_a_first_plan_with_every_price_known_is_never_told_about_unpriced_stops(store):
    connection, store_ids = store
    result, model = first_plan(connection, store_ids, ["jazz_brunch", "gallery_talk", "evening_comedy"], **NO_LIMIT)
    assert result["plan"].budget.unknown_price_items == 0
    prompt = model.last_prompt("ReplyText")
    assert "no published price" not in prompt
    assert "leaves those stops out" not in prompt


def test_a_first_plan_with_no_limit_and_an_unpriced_stop_is_told_the_total_leaves_it_out(store):
    connection, store_ids = store
    result, model = first_plan(connection, store_ids, ["jazz_brunch", "gallery_talk", "poetry"], **NO_LIMIT)
    assert result["plan"].budget.unknown_price_items == 1
    assert "One stop has no published price, so the total leaves it out." in model.last_prompt("ReplyText")


def test_a_plan_with_a_limit_and_an_unpriced_stop_is_told_it_cannot_be_confirmed_and_never_that_there_is_no_limit(store):
    connection, store_ids = store
    result, model = first_plan(connection, store_ids, ["jazz_brunch", "gallery_talk", "poetry"], budget_usd=60)
    assert result["plan"].budget.unknown_price_items == 1
    prompt = model.last_prompt("ReplyText")
    assert "One stop has no published price, so I can't confirm the plan fits your budget." in prompt
    assert "there is no budget limit" not in prompt
    assert "the total leaves" not in prompt


def change_turn(connection, session_id, store_ids, slots, instruction):
    change = patch(dates=None, window=None, start_location=None, budget_usd=None, change={"dates": [], "instruction": instruction})
    model = FakeModel({
        "GuardResult": PLAN_GUARD,
        "ConstraintsPatch": change,
        "SelectionResult": {"reason": "Following the request.", "slots": slots},
        "ReplyText": "fail",
    })
    result = run_turn(connection, session_id, instruction, model, no_embedding, live=None)
    return result, model


def notes_line(model):
    for line in model.last_prompt("ReplyText").splitlines():
        if line.startswith("Notes to pass on:"):
            return line
    return ""


def selected_titles(plan):
    titles = []
    for day in plan.days:
        for slot in day.slots:
            for option in slot.options:
                if option.candidate_id == slot.selected:
                    titles.append(option.title)
    return titles


def test_a_stop_picked_for_a_change_request_that_does_not_fit_is_explained(store):
    connection, store_ids = store
    museum = add_event(connection, "Grand Museum", "museum", "mn-07", 600, 1020, drop_in=True, price_cents=2500)
    connection.commit()
    first_plan(connection, store_ids, ["jazz_brunch", "gallery_talk", "evening_comedy"], budget_usd=30)
    session_id = latest_session(connection)
    slots = [{"pick": museum, "alternatives": []}, {"pick": store_ids["gallery_talk"], "alternatives": []}, {"pick": store_ids["evening_comedy"], "alternatives": []}]
    second, model = change_turn(connection, session_id, store_ids, slots, "Swap the first stop for a museum.")
    assert "Grand Museum" not in selected_titles(second["plan"])
    notes = notes_line(model)
    assert "Grand Museum costs $25" in notes
    assert "more than your $30 budget" in notes
    assert "Grand Museum costs $25" in second["reply"]


def test_a_change_request_that_leaves_the_day_as_it_was_still_says_why(store):
    connection, store_ids = store
    museum = add_event(connection, "Grand Museum", "museum", "mn-07", 600, 1020, drop_in=True, price_cents=3000)
    connection.commit()
    first, _model = first_plan(connection, store_ids, ["jazz_brunch", "gallery_talk"], budget_usd=30)
    session_id = latest_session(connection)
    slots = [{"pick": museum, "alternatives": []}]
    for slot in first["plan"].days[0].slots:
        slots.append({"pick": slot.selected, "alternatives": []})
    second, model = change_turn(connection, session_id, store_ids, slots, "Swap the first stop for a museum.")
    assert selected_titles(second["plan"]) == selected_titles(first["plan"])
    assert "What changed this turn: nothing, the plan stayed as it was" in model.last_prompt("ReplyText")
    notes = notes_line(model)
    assert "Grand Museum costs $30, and with $6 of fares there and back that comes to $36, more than your $30 budget." in notes


def test_the_panel_tip_is_added_by_code_once_at_the_end_of_the_first_reply(store):
    connection, store_ids = store
    result, model = first_plan(connection, store_ids, ["jazz_brunch", "gallery_talk"], reply={"reply": "Saturday starts with Jazz Brunch at 11:00 AM."}, budget_usd=60)
    assert result["reply"] == "Saturday starts with Jazz Brunch at 11:00 AM. Tap any choice in the panel to switch it."
    assert "tap" not in model.last_prompt("ReplyText").lower()
    session_id = latest_session(connection)
    slots = [{"pick": store_ids["late_jazz"], "alternatives": []}, {"pick": store_ids["gallery_talk"], "alternatives": []}]
    change = FakeModel({
        "GuardResult": PLAN_GUARD,
        "ConstraintsPatch": patch(dates=None, window=None, start_location=None, budget_usd=None, change={"dates": [], "instruction": "a later start"}),
        "SelectionResult": {"reason": "Later.", "slots": slots},
        "ReplyText": {"reply": "Now the day opens with Late Jazz Set."},
    })
    second = run_turn(connection, session_id, "a later start please", change, no_embedding, live=None)
    assert "Tap any choice" not in second["reply"]


def same_vector(queries):
    vectors = []
    for _query in queries:
        vectors.append(unit_vector())
    return vectors


def test_an_interest_with_no_stop_is_given_the_reason_code_found(store):
    connection, store_ids = store
    add_event(connection, "Ice Skating Session", "outdoors", "mn-05", 600, 1020, drop_in=True, price_cents=2000)
    connection.commit()
    model = FakeModel({
        "GuardResult": PLAN_GUARD,
        "ConstraintsPatch": patch(interests=["ice skating"], party_size=3, budget_usd=25, budget_per_person=False),
        "SelectionResult": picks(store_ids, ["jazz_brunch", "gallery_talk"]),
        "ReplyText": "fail",
    })
    result = run_turn(connection, create_session(connection), "Saturday for 3, ice skating", model, same_vector, live=None)
    assert "Ice Skating Session" not in selected_titles(result["plan"])
    expected = "ice skating: none of them, because Ice Skating Session costs $60 for 3 people, more than your $25 budget"
    assert expected in model.last_prompt("ReplyText")


def test_skating_and_skates_count_as_the_same_activity():
    assert names_every_word("ice skating", "New York's only outdoor ice rink. Bring your own skates or rent them.")
    assert names_every_word("dance", "A dancing class for adults")
    assert not names_every_word("ice skating", "An outdoor ice cream social")


def test_an_interest_reason_is_given_only_when_every_listing_for_it_is_blocked():
    saturday = datetime.date(2026, 12, 5)
    pricey = Absence("price", "Wollman Rink", [saturday], price_cents=15600, money_cents=2500)
    cheaper = Absence("price", "The Rink at Bryant Park", [saturday], price_cents=5616, money_cents=2500)
    open_one = Absence("rest_of_day", "Skating Hour", [saturday])
    assert interest_reason([pricey, cheaper]) is cheaper
    assert interest_reason([pricey, open_one]) is None
    assert interest_reason([]) is None


def test_an_interest_a_plan_stop_may_already_serve_gets_no_reason(store):
    connection, store_ids = store
    rink = add_event(connection, "Bryant Rink Session", "outdoors", "mn-05", 600, 1020, drop_in=True)
    connection.execute("UPDATE events SET tags = ? WHERE id = ?", ('["ice"]', int(rink.split(":")[1])))
    add_event(connection, "Ice Skating Lesson", "outdoors", "mn-05", 600, 1020, drop_in=True, price_cents=2000)
    connection.commit()
    model = FakeModel({
        "GuardResult": PLAN_GUARD,
        "ConstraintsPatch": patch(interests=["ice skating"], party_size=3, budget_usd=25, budget_per_person=False),
        "SelectionResult": {"reason": "Rink.", "slots": [{"pick": rink, "alternatives": []}, {"pick": store_ids["gallery_talk"], "alternatives": []}]},
        "ReplyText": "fail",
    })
    result = run_turn(connection, create_session(connection), "Saturday for 3, ice skating", model, same_vector, live=None)
    assert "Bryant Rink Session" in selected_titles(result["plan"])
    prompt = model.last_prompt("ReplyText")
    assert "ice skating: none of them" in prompt
    assert "because" not in prompt.split("ice skating: none of them")[1].split("\n")[0]


def test_the_word_limit_counts_the_panel_tip(store):
    connection, store_ids = store
    long_reply = {"reply": " ".join(["Saturday starts with Jazz Brunch."] + ["It is a lovely relaxed day out."] * 12)}
    assert len(long_reply["reply"].split()) <= 90
    _result, model = first_plan(connection, store_ids, ["jazz_brunch", "gallery_talk"], reply=long_reply, budget_usd=60)
    assert model.count("ReplyText") == 2
