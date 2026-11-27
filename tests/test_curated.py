import datetime

import pytest

from planner import config, db
from planner.ingest import load
from planner.ingest.prices import parse_exceptions, parse_weekly_hours, stated_free
from planner.memory.knowledge import visitable_venues_open_on


@pytest.fixture
def loaded(tmp_path):
    connection = db.connect(tmp_path / "store.db")
    staging = tmp_path / "staging"
    staging.mkdir()
    load.load_store(connection, staging, config.CURATED_DIR)
    yield connection
    connection.close()


def open_slugs(connection, plan_date):
    slugs = {}
    for row in visitable_venues_open_on(connection, plan_date):
        source_id = connection.execute("SELECT source_id FROM venues WHERE id = ?", (row["id"],)).fetchone()[0]
        slugs[source_id] = (row["open_min"], row["close_min"])
    return slugs


@pytest.mark.parametrize(
    ("text", "free"),
    [
        ("This event is free and open to the public.", True),
        ("GreenThumb's events are free and open to the public.", True),
        ("Join us for a free, year-round fitness program!", False),
        ("Visiting during those hours will be free. Please RSVP.", False),
        ("A judgement free zone while we dance.", False),
        ("The class uses free weights.", False),
        ("Free and open to the public. Suggested donation $5.", False),
        ("Admission is free with paid admission to the zoo.", False),
        ("", False),
        (None, False),
    ],
)
def test_only_an_unconditional_statement_makes_an_event_free(text, free):
    assert (stated_free(text) is not None) == free


def test_an_event_without_a_free_statement_keeps_an_unknown_price():
    assert load.stated_price("Learn to identify trees in winter.") == (None, None)
    price, basis = load.stated_price("Bring a friend. This tour is free. Meet at the gate.")
    assert price == 0
    assert basis == 'The listing says: "This tour is free."'


def test_hours_parse_every_weekday_and_reject_gaps():
    hours = parse_weekly_hours("mon closed; tue 10:00-15:30; wed 10:00-15:30; thu 10:00-15:30; fri 10:00-15:30; sat 10:00-15:30; sun 10:00-15:30")
    assert 0 not in hours
    assert hours[1] == (600, 930)
    with pytest.raises(ValueError):
        parse_weekly_hours("mon 10:00-17:00")
    assert parse_exceptions("2026-12-24 10:30-16:00; 2026-12-25 closed") == {"2026-12-24": (630, 960), "2026-12-25": None}


def test_curated_venues_load_with_sources_rules_and_no_vectors_yet(loaded):
    rows = loaded.execute("SELECT source_id, admission_cents, source_url, verified_at, price_check_text, embedding FROM venues WHERE source = 'curated'").fetchall()
    assert len(rows) == 7
    for row in rows:
        assert row["source_url"].startswith("https://")
        assert row["verified_at"]
        assert row["price_check_text"]
        assert not any(row["embedding"])
    rules = loaded.execute("SELECT COUNT(*) FROM discount_rules").fetchone()[0]
    assert rules == 15


def test_date_exceptions_and_seasonal_hours_decide_who_is_open(loaded):
    christmas = open_slugs(loaded, datetime.date(2026, 12, 25))
    assert "moma" not in christmas
    assert "high-line" in christmas
    christmas_eve = open_slugs(loaded, datetime.date(2026, 12, 24))
    assert christmas_eve["guggenheim"] == (630, 960)
    # The Whitney is closed on Tuesdays but opens on Tuesday, December 22.
    assert "whitney" not in open_slugs(loaded, datetime.date(2026, 12, 15))
    assert open_slugs(loaded, datetime.date(2026, 12, 22))["whitney"] == (630, 1080)
    # The High Line's verified winter hours start on December 1.
    assert "high-line" not in open_slugs(loaded, datetime.date(2026, 11, 28))
    # Brooklyn Botanic Garden's winter hours were only verified through December.
    assert "brooklyn-botanic-garden" not in open_slugs(loaded, datetime.date(2027, 1, 5))


def test_reloading_keeps_one_set_of_hours_and_rules(loaded, tmp_path):
    load.load_store(loaded, tmp_path / "staging", config.CURATED_DIR)
    assert loaded.execute("SELECT COUNT(*) FROM discount_rules").fetchone()[0] == 15
    assert loaded.execute("SELECT COUNT(*) FROM venue_hour_exceptions").fetchone()[0] == 11
    assert loaded.execute("SELECT COUNT(*) FROM venues WHERE source = 'curated'").fetchone()[0] == 7
