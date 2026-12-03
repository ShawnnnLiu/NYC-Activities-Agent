import csv
import datetime
import json

import pytest

from planner import config, db
from planner.ingest import load
from planner.ingest.prices import parse_exceptions, parse_weekly_hours, stated_free
from planner.live.lookup import split_price_check
from planner.memory.knowledge import visitable_venues_open_on
from planner.orchestrator.constraints import load_place_names, resolve_place
from planner.tools import price_items


@pytest.fixture
def loaded(tmp_path):
    connection = db.connect(tmp_path / "store.db")
    staging = tmp_path / "staging"
    staging.mkdir()
    load.load_store(connection, staging, config.CURATED_DIR)
    yield connection
    connection.close()


def curated_csv(name):
    with open(config.CURATED_DIR / name, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def exception_count():
    total = 0
    for row in curated_csv("venues.csv"):
        total = total + len(parse_exceptions(row["hour_exceptions"]))
    return total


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
    assert len(rows) == len(curated_csv("venues.csv"))
    checked = 0
    for row in rows:
        assert row["source_url"].startswith("https://")
        assert row["verified_at"]
        assert not any(row["embedding"])
        if row["price_check_text"]:
            checked = checked + 1
    # A price check text is set only where the page's exact wording was seen.
    assert checked >= 7
    rules = loaded.execute("SELECT COUNT(*) FROM discount_rules").fetchone()[0]
    assert rules == len(curated_csv("discount_rules.csv"))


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
    assert loaded.execute("SELECT COUNT(*) FROM discount_rules").fetchone()[0] == len(curated_csv("discount_rules.csv"))
    assert loaded.execute("SELECT COUNT(*) FROM venue_hour_exceptions").fetchone()[0] == exception_count()
    assert loaded.execute("SELECT COUNT(*) FROM venues WHERE source = 'curated'").fetchone()[0] == len(curated_csv("venues.csv"))


def rules_on(connection, slug, plan_date):
    rows = connection.execute(
        "SELECT discount_rules.* FROM discount_rules JOIN venues ON venues.id = discount_rules.venue_id "
        "WHERE venues.source_id = ? ORDER BY discount_rules.id",
        (slug,),
    ).fetchall()
    day = plan_date.isoformat()
    applying = []
    for rule in rows:
        if rule["valid_from"] and day < rule["valid_from"]:
            continue
        if rule["valid_to"] and day > rule["valid_to"]:
            continue
        if rule["weekdays"] and plan_date.weekday() not in json.loads(rule["weekdays"]):
            continue
        applying.append(rule)
    return applying


def program_names(rules):
    names = []
    for rule in rules:
        names.append(rule["program"])
    return names


def rule_named(rules, program):
    for rule in rules:
        if rule["program"] == program:
            return rule
    return None


def test_the_met_is_open_on_thursdays_and_closed_on_new_years_day(loaded):
    assert open_slugs(loaded, datetime.date(2026, 12, 3))["met-fifth-avenue"] == (600, 1020)
    assert "met-fifth-avenue" not in open_slugs(loaded, datetime.date(2027, 1, 1))
    assert "met-fifth-avenue" not in open_slugs(loaded, datetime.date(2026, 12, 2))


def test_the_guggenheim_holiday_week_has_longer_hours_and_later_pay_what_you_wish(loaded):
    assert open_slugs(loaded, datetime.date(2026, 12, 28))["guggenheim"] == (570, 1110)
    assert open_slugs(loaded, datetime.date(2026, 12, 31))["guggenheim"] == (630, 1050)
    sundays = [(datetime.date(2026, 12, 20), (960, 1050)), (datetime.date(2026, 12, 27), (1020, 1110)), (datetime.date(2027, 1, 3), (960, 1050))]
    for plan_date, window in sundays:
        windows = []
        for rule in rules_on(loaded, "guggenheim", plan_date):
            if rule["price_type"] == "pay_what_you_wish":
                windows.append((rule["start_min"], rule["end_min"]))
        assert windows == [window], plan_date


def test_brooklyn_botanic_garden_daytime_admission_is_pay_what_you_wish_through_january_15(loaded):
    lightscape = rule_named(rules_on(loaded, "brooklyn-botanic-garden", datetime.date(2026, 12, 5)), "lightscape_daytime")
    assert lightscape is not None
    assert lightscape["price_type"] == "pay_what_you_wish"
    assert lightscape["value"] is None
    assert lightscape["requires_flag"] is None
    assert lightscape["valid_to"] == "2027-01-15"
    assert "lightscape_daytime" not in program_names(rules_on(loaded, "brooklyn-botanic-garden", datetime.date(2027, 1, 16)))
    venue = loaded.execute("SELECT admission_cents, price_basis FROM venues WHERE source_id = 'brooklyn-botanic-garden'").fetchone()
    assert venue["admission_cents"] == 2200
    assert "pay what you wish through 2027-01-15" in venue["price_basis"]


def test_whitney_free_friday_nights_needs_a_free_ticket(loaded):
    free_nights = rule_named(rules_on(loaded, "whitney", datetime.date(2026, 12, 4)), "free_friday_nights")
    assert free_nights["needs_advance_step"] == 1
    assert "tickets are required" in free_nights["advance_step"]
    assert free_nights["notes"] is None


def test_every_curated_row_was_rechecked_on_or_after_2026_11_30(loaded):
    for row in loaded.execute("SELECT source_id, verified_at FROM venues WHERE source = 'curated'"):
        assert row["verified_at"] >= "2026-11-30", row["source_id"]
    for row in loaded.execute("SELECT program, verified_at FROM discount_rules"):
        assert row["verified_at"] >= "2026-11-30", row["program"]


def test_each_price_check_names_its_label_and_the_recorded_price(loaded):
    rows = loaded.execute("SELECT source_id, admission_cents, price_check_text FROM venues WHERE source = 'curated'").fetchall()
    for row in rows:
        if row["price_check_text"] is None:
            continue
        label, cents = split_price_check(row["price_check_text"])
        assert label, row["source_id"]
        if row["admission_cents"] == 0:
            assert cents is None, row["source_id"]
        else:
            assert cents == row["admission_cents"], row["source_id"]


def test_the_short_names_visitors_use_for_landmarks_place_a_start(loaded):
    names = load_place_names(loaded)
    expected = {
        "from the Met": "mn-64",
        "the Met": "mn-64",
        "the Guggenheim": "mn-08",
        "near Grand Central": "mn-05",
        "AMNH": "mn-07",
        "MoMA": "mn-05",
        "the Whitney": "mn-02",
        "near the High Line": "mn-04",
    }
    for text, neighborhood_id in expected.items():
        assert resolve_place(text, names).neighborhood_id == neighborhood_id, text


def test_seasonal_venues_open_only_on_their_dates(loaded):
    assert "rockefeller-tree-lighting" in open_slugs(loaded, datetime.date(2026, 12, 2))
    assert "rockefeller-tree-lighting" not in open_slugs(loaded, datetime.date(2026, 12, 9))
    assert open_slugs(loaded, datetime.date(2026, 12, 6))["holiday-nostalgia-train"] == (600, 1020)
    assert "holiday-nostalgia-train" not in open_slugs(loaded, datetime.date(2027, 1, 3))
    # The rink stays open to midnight through January 3, then closes at 10pm.
    assert open_slugs(loaded, datetime.date(2026, 12, 12))["bryant-park-rink"] == (480, 1440)
    assert open_slugs(loaded, datetime.date(2027, 1, 12))["bryant-park-rink"] == (480, 1320)
    assert "bryant-park-holiday-shops" not in open_slugs(loaded, datetime.date(2027, 1, 4))
    # Lightscape is closed on its 21+ and benefit nights, and the Union Square market ends on Christmas Eve.
    assert "bbg-lightscape" in open_slugs(loaded, datetime.date(2026, 12, 12))
    assert "bbg-lightscape" not in open_slugs(loaded, datetime.date(2026, 12, 10))
    assert "union-square-holiday-market" in open_slugs(loaded, datetime.date(2026, 12, 24))
    assert "union-square-holiday-market" not in open_slugs(loaded, datetime.date(2026, 12, 26))
    # The Brooklyn menorah is lit at a different time on each night of Chanukah.
    assert open_slugs(loaded, datetime.date(2026, 12, 5))["brooklyn-menorah-lighting"] == (1155, 1215)
    assert open_slugs(loaded, datetime.date(2026, 12, 11))["brooklyn-menorah-lighting"] == (930, 990)
    assert "brooklyn-menorah-lighting" not in open_slugs(loaded, datetime.date(2026, 12, 12))


def test_a_day_priced_venue_gets_its_price_from_the_rule_for_that_date(loaded):
    peak = [rule["value"] for rule in rules_on(loaded, "wollman-rink", datetime.date(2026, 12, 2)) if rule["program"] == "peak_day"]
    off_peak = [rule["value"] for rule in rules_on(loaded, "wollman-rink", datetime.date(2027, 1, 12)) if rule["program"] == "off_peak_day"]
    prime = [rule["program"] for rule in rules_on(loaded, "wollman-rink", datetime.date(2026, 12, 19)) if rule["program"].endswith("_day")]
    # Day prices include the $12 skate rental, since most visitors rent.
    assert peak == [4000]
    assert off_peak == [2800]
    assert prime == []


def test_weekly_hours_and_day_prices_reach_february(loaded):
    assert "met-fifth-avenue" in open_slugs(loaded, datetime.date(2027, 2, 13))
    assert "met-fifth-avenue" not in open_slugs(loaded, datetime.date(2027, 3, 13))
    # Wollman stays open to its season end on March 16, with a price rule for each February day.
    assert "wollman-rink" in open_slugs(loaded, datetime.date(2027, 3, 10))
    assert "wollman-rink" not in open_slugs(loaded, datetime.date(2027, 3, 20))
    assert [r["value"] for r in rules_on(loaded, "wollman-rink", datetime.date(2027, 2, 6)) if r["program"] == "peak_day"] == [4000]
    assert [r["value"] for r in rules_on(loaded, "wollman-rink", datetime.date(2027, 2, 9)) if r["program"] == "off_peak_day"] == [2800]
    assert "free_day" in [r["program"] for r in rules_on(loaded, "whitney", datetime.date(2027, 2, 14))]


def test_the_911_memorial_is_free_and_the_museum_is_priced_with_its_free_times(loaded):
    tuesday = datetime.date(2026, 12, 8)
    assert {"911-memorial", "911-museum"} <= set(open_slugs(loaded, tuesday))
    memorial = rink_price(loaded, "911-memorial", tuesday)
    museum = rink_price(loaded, "911-museum", tuesday)
    assert memorial.final_cents == 0
    assert museum.final_cents == 3600
    assert "ny_first_sunday" in [r["program"] for r in rules_on(loaded, "911-museum", datetime.date(2026, 12, 6))]
    assert "free_hours" in [r["program"] for r in rules_on(loaded, "911-museum", datetime.date(2026, 12, 7))]


def rink_price(connection, slug, plan_date):
    venue_id = connection.execute("SELECT id FROM venues WHERE source_id = ?", (slug,)).fetchone()["id"]
    return price_items.venue_price(connection, venue_id, plan_date, [], 1, 600, datetime.date(2026, 12, 1))


def test_a_rink_counts_the_skate_rental_and_offers_own_skates_as_a_saving(loaded):
    bryant = rink_price(loaded, "bryant-park-rink", datetime.date(2026, 12, 12))
    assert bryant.final_cents == 1872
    assert bryant.potential_final_cents == 0
    assert bryant.potential_rule.advance_step == "Bring your own skates"
    # On a Prime day Wollman's list price is $40 admission plus $12 rental, and own skates take the rental off.
    wollman = rink_price(loaded, "wollman-rink", datetime.date(2026, 12, 19))
    assert wollman.final_cents == 5200
    assert wollman.potential_final_cents == 4000


def test_the_nypl_holiday_week_changes_are_dated_exceptions(loaded):
    assert open_slugs(loaded, datetime.date(2026, 12, 4))["nypl-schwarzman"] == (750, 1080)
    assert "nypl-schwarzman" not in open_slugs(loaded, datetime.date(2026, 12, 6))
    assert open_slugs(loaded, datetime.date(2026, 12, 13))["nypl-schwarzman"] == (780, 1020)
