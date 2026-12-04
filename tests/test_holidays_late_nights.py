"""Holidays when indoor places close, plans that end late at night, and interests no listing serves."""
import datetime

import numpy as np
import pytest

from planner.memory.knowledge import (
    closure_day_name,
    early_closing_day_name,
    thanksgiving,
    visitable_venues_open_on,
)
from planner.memory.session import create_session
from planner.orchestrator.nodes.fill_constraints import holiday_notes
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
    unit_vector,
)

CHRISTMAS = datetime.date(2026, 12, 25)


def test_the_holidays_when_most_indoor_places_close():
    assert thanksgiving(2026) == datetime.date(2026, 11, 26)
    assert closure_day_name(CHRISTMAS) == "Christmas Day"
    assert closure_day_name(datetime.date(2027, 1, 1)) == "New Year's Day"
    assert closure_day_name(datetime.date(2026, 11, 26)) == "Thanksgiving"
    assert closure_day_name(datetime.date(2026, 12, 26)) is None
    assert early_closing_day_name(datetime.date(2026, 12, 24)) == "Christmas Eve"


def test_holiday_notes_say_what_was_left_out_or_what_to_check():
    notes = holiday_notes([datetime.date(2026, 12, 24), CHRISTMAS, datetime.date(2026, 12, 26)])
    assert notes == [
        "Many places close early on Christmas Eve, so check each place's hours before you go on Thu, Dec 24.",
        "Many places close on Christmas Day, so on Fri, Dec 25 I left out indoor places whose holiday hours I haven't checked.",
    ]


def add_venue(connection, name, category, exception=None):
    cursor = connection.execute(
        "INSERT INTO venues (source, source_id, name, neighborhood_id, category, visitable, visit_min, embedding, verified_at, source_url) "
        "VALUES ('curated', ?, ?, 'mn-05', ?, 1, 60, ?, '2026-11-30', 'https://example.org')",
        (name, name, category, np.zeros(768, dtype=np.float32).tobytes()),
    )
    venue_id = cursor.lastrowid
    connection.execute("INSERT INTO venue_hours (venue_id, weekday, open_min, close_min) VALUES (?, ?, 600, 1080)", (venue_id, CHRISTMAS.weekday()))
    if exception is not None:
        connection.execute("INSERT INTO venue_hour_exceptions (venue_id, date, open_min, close_min) VALUES (?, ?, ?, ?)", (venue_id, CHRISTMAS.isoformat(), exception[0], exception[1]))
    return venue_id


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PLANNER_TODAY", TODAY)
    connection, ids = seeded_store(tmp_path / "store.db")
    yield connection, ids
    connection.close()


def test_on_christmas_only_checked_indoor_venues_and_open_air_places_are_open(store):
    connection, _ids = store
    add_venue(connection, "Library Without Holiday Hours", "other")
    add_venue(connection, "Museum Closed For Christmas", "museum", (None, None))
    add_venue(connection, "Museum Checked Open", "museum", (720, 1020))
    add_venue(connection, "A Park", "outdoors")
    connection.commit()
    names = {}
    for venue in visitable_venues_open_on(connection, CHRISTMAS):
        names[venue["name"]] = (venue["open_min"], venue["close_min"])
    assert names == {"Museum Checked Open": (720, 1020), "A Park": (600, 1080)}
    names_next_day = set()
    for venue in visitable_venues_open_on(connection, CHRISTMAS - datetime.timedelta(days=7)):
        names_next_day.add(venue["name"])
    assert "Library Without Holiday Hours" in names_next_day


def model_for(ids, **overrides):
    replies = {"GuardResult": PLAN_GUARD, "ConstraintsPatch": patch(), "SelectionResult": selection(ids), "ReplyText": {"reply": "Here is your Saturday."}}
    replies.update(overrides)
    return FakeModel(replies)


def test_a_day_that_ends_after_ten_warns_about_the_trip_home(store):
    connection, ids = store
    late_show = add_event(connection, "Midnight Show", "music", "mn-05", 1320, 1440, price_cents=0)
    connection.commit()
    night = {"reason": "A late night.", "slots": [{"pick": late_show, "alternatives": []}]}
    model = model_for(ids, ConstraintsPatch=patch(window={"start": "20:00", "end": "01:00"}), SelectionResult=night)
    result = run_turn(connection, create_session(connection), "Saturday night", model, no_embedding, live=None)
    assert result["plan"].warnings == [
        "Sat, Dec 5 ends at 12:00 AM (next day). Check late-night subway service or a ride for your trip home before you go."
    ]


def test_a_day_that_ends_early_has_no_late_night_warning(store):
    connection, ids = store
    result = run_turn(connection, create_session(connection), "Saturday", model_for(ids), no_embedding, live=None)
    assert result["plan"].warnings == []


def embed_each(queries):
    vectors = []
    for _query in queries:
        vectors.append(unit_vector())
    return np.stack(vectors)


def test_an_interest_no_listing_serves_gets_the_real_reason(store):
    connection, ids = store
    model = model_for(ids, ConstraintsPatch=patch(interests=["nightclubs"]))
    run_turn(connection, create_session(connection), "Saturday, nightclubs", model, embed_each, live=None)
    assert "nightclubs: none of them, because I don't have any nightlife listings on Sat, Dec 5" in model.last_prompt("ReplyText")


@pytest.mark.parametrize("interest", ["museos", "fun for the kids"])
def test_an_interest_that_names_no_kind_gets_no_made_up_reason(store, interest):
    connection, ids = store
    model = model_for(ids, ConstraintsPatch=patch(interests=[interest]))
    run_turn(connection, create_session(connection), "Saturday, " + interest, model, embed_each, live=None)
    assert "I don't have any" not in model.last_prompt("ReplyText")
