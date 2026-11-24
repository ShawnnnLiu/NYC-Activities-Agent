from planner.ingest import nyc_permitted_events


def make_row(event_id, event_type="Plaza Event", borough="Manhattan", start="2026-12-05T10:00:00.000", end="2026-12-05T18:00:00.000"):
    return {
        "event_id": event_id,
        "event_name": "Holiday Street Fair",
        "start_date_time": start,
        "end_date_time": end,
        "event_agency": "Street Activity Permit Office",
        "event_type": event_type,
        "event_borough": borough,
        "event_location": "Broadway between W 96th St and W 86th St",
        "community_board": "7,",
    }


def extract(rows):
    return nyc_permitted_events.extract({"rows": rows}, "2026-11-23T21:00:00-05:00")


def test_keeps_public_event_types_in_manhattan_and_brooklyn():
    rows = [
        make_row("1"),
        make_row("2", borough="Brooklyn", event_type="Farmers Market"),
        make_row("3", event_type="Sport - Youth"),
        make_row("4", event_type="Special Event"),
        make_row("5", borough="Queens"),
        make_row("6", event_type="Street Event"),
    ]
    kept = set()
    for record in extract(rows):
        kept.add(record.details["event_id"])
    assert kept == {"1", "2"}


def test_drops_permits_that_span_more_than_a_day():
    rows = [
        make_row("1", start="2026-11-15T07:00:00.000", end="2027-01-06T09:00:00.000"),
        make_row("2", start="2026-12-05T10:00:00.000", end="2026-12-06T10:00:00.000"),
    ]
    kept = []
    for record in extract(rows):
        kept.append(record.details["event_id"])
    assert kept == ["2"]


def test_drops_events_that_ended_before_the_fetch_date():
    rows = [make_row("1", start="2026-11-20T10:00:00.000", end="2026-11-20T12:00:00.000")]
    assert extract(rows) == []


def test_same_event_on_several_dates_gets_one_record_per_date():
    rows = [
        make_row("1", start="2026-12-05T10:00:00.000"),
        make_row("1", start="2026-12-06T10:00:00.000", end="2026-12-06T18:00:00.000"),
    ]
    ids = []
    for record in extract(rows):
        ids.append(record.record_id)
    assert ids == [
        "nyc_permitted_events:1:2026-12-05T10:00",
        "nyc_permitted_events:1:2026-12-06T10:00",
    ]


def test_exact_duplicate_rows_get_unique_ids():
    rows = [make_row("1"), make_row("1")]
    ids = []
    for record in extract(rows):
        ids.append(record.record_id)
    assert ids == [
        "nyc_permitted_events:1:2026-12-05T10:00",
        "nyc_permitted_events:1:2026-12-05T10:00-2",
    ]
