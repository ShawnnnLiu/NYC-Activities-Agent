import datetime
import sqlite3

import pytest

from planner.memory.session import create_session, load_session
from planner.models import Constraints, PlanRefresh
from planner.orchestrator.constraints import refresh_dates
from planner.orchestrator.nodes import retrieve_and_price
from planner.orchestrator.plan_updates import day_on
from planner.orchestrator.swap import apply_swap
from planner.orchestrator.turn import run_turn
from tests.planner_store import (
    PLAN_GUARD,
    SATURDAY,
    SUNDAY,
    TODAY,
    FakeModel,
    add_event,
    no_embedding,
    patch,
    seeded_store,
)

SATURDAY_DATE = datetime.date.fromisoformat(SATURDAY)
SUNDAY_DATE = datetime.date.fromisoformat(SUNDAY)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection, ids = seeded_store(tmp_path / "store.db")
    ids["sunday_market"] = add_event(connection, "Sunday Market", "market_food", "mn-04", 600, 1080, drop_in=True, date=SUNDAY)
    ids["sunday_gallery"] = add_event(connection, "Sunday Gallery Talk", "art", "mn-07", 840, 900, date=SUNDAY)
    ids["sunday_jazz"] = add_event(connection, "Sunday Jazz", "music", "mn-02", 660, 750, date=SUNDAY)
    ids["sunday_walk"] = add_event(connection, "Sunday Walk", "tour_talk", "mn-07", 930, 990, date=SUNDAY)
    ids["sunday_poetry"] = add_event(connection, "Sunday Poetry", "other", "mn-05", 1150, 1210, price_cents=1000, date=SUNDAY)
    connection.commit()
    yield connection, ids
    connection.close()


class RecordingLookup:
    def __init__(self):
        self.listing_calls = []
        self.price_calls = []

    def prepare_listings(self, plan_date, refresh=False, too_few=False):
        self.listing_calls.append((plan_date, refresh, too_few))
        return []

    def verify_prices(self, venue_ids, refresh=False):
        self.price_calls.append((list(venue_ids), refresh))
        return 0


def weekend_patch():
    dates = [{"iso": SATURDAY, "weekday": "saturday", "phrase": "Saturday"}, {"iso": SUNDAY, "weekday": "sunday", "phrase": "Sunday"}]
    return patch(dates=dates, budget_usd=None, budget_no_limit=True, pace="relaxed")


def refresh_patch(*dates, change=None):
    return patch(dates=None, window=None, start_location=None, budget_usd=None, change=change, refresh={"dates": list(dates)})


def stops(day):
    found = []
    for slot in day.slots:
        for option in slot.options:
            if option.candidate_id == slot.selected:
                found.append((slot.selected, option.start_min, option.end_min))
    return found


def option_ids(slot):
    ids = []
    for option in slot.options:
        ids.append(option.candidate_id)
    return ids


def planned_and_swapped(connection):
    """Plan the weekend, then switch the first stop of each day the way the panel does."""
    session_id = create_session(connection)
    model = FakeModel({"GuardResult": PLAN_GUARD, "ConstraintsPatch": weekend_patch(), "SelectionResult": "fail", "ReplyText": {"reply": "ok"}})
    run_turn(connection, session_id, "Saturday and Sunday 10 to 9 from Times Square, no budget limit", model, no_embedding, live=None)
    for plan_date in (SATURDAY_DATE, SUNDAY_DATE):
        plan = load_session(connection, session_id)["plan"]
        slot = day_on(plan, plan_date).slots[0]
        target = None
        for option in slot.options:
            if option.candidate_id != slot.selected and option.swap_safe and target is None:
                target = option
        apply_swap(connection, session_id, plan_date, slot.slot_id, target.candidate_id, plan.version)
    return session_id, load_session(connection, session_id)["plan"]


def refresh_turn(connection, session_id, message, refresh, live=None):
    model = FakeModel({"GuardResult": PLAN_GUARD, "ConstraintsPatch": refresh, "SelectionResult": "fail", "ReplyText": "fail"})
    if live is None:
        result = run_turn(connection, session_id, message, model, no_embedding, live=None)
    else:
        result = run_turn(connection, session_id, message, model, no_embedding, live=lambda connection, log: live)
    return result, model


def test_refreshing_one_date_keeps_the_picks_and_swaps_on_every_date(store):
    connection, _ids = store
    session_id, before = planned_and_swapped(connection)
    live = RecordingLookup()
    result, model = refresh_turn(connection, session_id, "Check the latest prices for Saturday", refresh_patch(SATURDAY), live)
    assert result["outcome"] == "valid_plan"
    assert model.count("SelectionResult") == 0
    for plan_date in (SATURDAY_DATE, SUNDAY_DATE):
        assert stops(day_on(result["plan"], plan_date)) == stops(day_on(before, plan_date))
    assert live.listing_calls[0] == (SATURDAY_DATE, True, False)
    for plan_date, _refresh, _too_few in live.listing_calls:
        assert plan_date == SATURDAY_DATE
    assert live.price_calls == [([], True)]
    assert "I rechecked the listings and prices for Sat, Dec 5 and your 4 stops are unchanged." in result["reply"]
    slot = day_on(result["plan"], SATURDAY_DATE).slots[0]
    other = None
    for option in slot.options:
        if option.candidate_id != slot.selected and option.swap_safe and other is None:
            other = option
    swapped = apply_swap(connection, session_id, SATURDAY_DATE, slot.slot_id, other.candidate_id, result["plan"].version)
    assert day_on(swapped, SATURDAY_DATE).slots[0].selected == other.candidate_id


def test_refreshing_without_a_date_rechecks_every_date_and_keeps_the_picks(store):
    connection, _ids = store
    session_id, before = planned_and_swapped(connection)
    live = RecordingLookup()
    result, model = refresh_turn(connection, session_id, "Get me the latest listings", refresh_patch(), live)
    assert model.count("SelectionResult") == 0
    for plan_date in (SATURDAY_DATE, SUNDAY_DATE):
        assert stops(day_on(result["plan"], plan_date)) == stops(day_on(before, plan_date))
    refreshed = []
    for plan_date, refresh, too_few in live.listing_calls:
        if refresh:
            refreshed.append(plan_date)
    assert refreshed == [SATURDAY_DATE, SUNDAY_DATE]


def test_a_pick_that_is_no_longer_listed_is_replaced_and_the_others_keep_their_times(store):
    connection, ids = store
    session_id, before = planned_and_swapped(connection)
    saturday_before = day_on(before, SATURDAY_DATE)
    assert saturday_before.slots[0].selected == ids["jazz_brunch"]
    connection.execute("DELETE FROM events WHERE id = ?", (int(ids["jazz_brunch"].split(":")[1]),))
    connection.commit()
    result, model = refresh_turn(connection, session_id, "Refresh Saturday", refresh_patch(SATURDAY))
    assert model.count("SelectionResult") == 0
    saturday_after = day_on(result["plan"], SATURDAY_DATE)
    assert stops(saturday_after)[1:] == stops(saturday_before)[1:]
    replacement = saturday_after.slots[0].selected
    assert replacement != ids["jazz_brunch"]
    assert replacement in option_ids(saturday_before.slots[0])
    assert stops(day_on(result["plan"], SUNDAY_DATE)) == stops(day_on(before, SUNDAY_DATE))
    assert "Jazz Brunch is no longer available on Sat, Dec 5." in result["reply"]
    assert "New on Sat, Dec 5: Chelsea Market Walk." in result["reply"]


def test_a_new_price_on_a_kept_pick_is_used_and_reported(store):
    connection, ids = store
    session_id, before = planned_and_swapped(connection)
    connection.execute("UPDATE events SET list_price_cents = 2500 WHERE id = ?", (int(ids["park_tour"].split(":")[1]),))
    connection.commit()
    result, _model = refresh_turn(connection, session_id, "Check the latest prices for Saturday", refresh_patch(SATURDAY))
    saturday = day_on(result["plan"], SATURDAY_DATE)
    assert stops(saturday) == stops(day_on(before, SATURDAY_DATE))
    for slot in saturday.slots:
        if slot.selected == ids["park_tour"]:
            assert slot.options[0].price.final_cents == 2500
    assert result["plan"].budget.admissions_cents == 2500 + 1500 + 1000
    assert "Park Tour on Sat, Dec 5 now costs $25." in result["reply"]


def test_a_pick_whose_listed_time_moved_is_rescheduled_at_the_new_time(store):
    connection, ids = store
    session_id, before = planned_and_swapped(connection)
    connection.execute("UPDATE events SET start_min = 800, end_min = 860 WHERE id = ?", (int(ids["gallery_talk"].split(":")[1]),))
    connection.commit()
    result, model = refresh_turn(connection, session_id, "Refresh Saturday", refresh_patch(SATURDAY))
    assert model.count("SelectionResult") == 0
    saturday = day_on(result["plan"], SATURDAY_DATE)
    picks = []
    for candidate_id, start_min, end_min in stops(saturday):
        picks.append(candidate_id)
        if candidate_id == ids["gallery_talk"]:
            assert (start_min, end_min) == (800, 860)
    kept_before = []
    for candidate_id, _start, _end in stops(day_on(before, SATURDAY_DATE)):
        kept_before.append(candidate_id)
    assert picks == kept_before
    assert "Some times on Sat, Dec 5 changed to fit the updated listings." in result["reply"]


def test_a_failed_search_keeps_the_refreshed_day_as_it_was(store, monkeypatch):
    connection, _ids = store
    session_id, before = planned_and_swapped(connection)

    def broken_search(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(retrieve_and_price, "search_events", broken_search)
    result, _model = refresh_turn(connection, session_id, "Refresh Saturday", refresh_patch(SATURDAY))
    assert result["outcome"] == "valid_plan"
    for plan_date in (SATURDAY_DATE, SUNDAY_DATE):
        assert stops(day_on(result["plan"], plan_date)) == stops(day_on(before, plan_date))
    assert "I could not recheck Sat, Dec 5, so it is unchanged." in result["reply"]


def test_a_refresh_with_a_change_on_the_same_date_picks_again(store):
    connection, _ids = store
    session_id, before = planned_and_swapped(connection)
    change = {"dates": [SATURDAY], "instruction": "something calmer in the evening"}
    result, model = refresh_turn(connection, session_id, "Refresh Saturday and make the evening calmer", refresh_patch(SATURDAY, change=change))
    assert model.count("SelectionResult") > 0
    assert stops(day_on(result["plan"], SUNDAY_DATE)) == stops(day_on(before, SUNDAY_DATE))


def test_a_refresh_covers_the_planned_dates_it_names_or_else_all_of_them():
    constraints = Constraints(dates=[SATURDAY_DATE, SUNDAY_DATE])
    assert refresh_dates(PlanRefresh(dates=[SUNDAY]), constraints) == [SUNDAY_DATE]
    assert refresh_dates(PlanRefresh(dates=[]), constraints) == [SATURDAY_DATE, SUNDAY_DATE]
    assert refresh_dates(PlanRefresh(dates=["2026-12-12", "not a date"]), constraints) == [SATURDAY_DATE, SUNDAY_DATE]
