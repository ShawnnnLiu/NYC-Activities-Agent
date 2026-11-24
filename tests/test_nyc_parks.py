from planner.ingest import nyc_parks


def make_event(guid, park_ids, coordinates="40.8594, -73.9341"):
    return {
        "title": "Forest Fitness",
        "guid": guid,
        "link": "http://www.nycgovparks.org/events/2026/11/24/forest-fitness",
        "description": "Join us on Saturdays!This class meets at the garden.",
        "registration_url": None,
        "parkids": park_ids,
        "parknames": "Fort Tryon Park",
        "startdate": "2026-11-24",
        "enddate": "2026-11-24",
        "starttime": "7:30 am",
        "endtime": "8:30 am",
        "location": "Margaret Corbin Circle",
        "categories": "Fitness | Outdoor Fitness",
        "coordinates": coordinates,
        "contact_phone": "212-000-0000",
    }


def test_parse_clock():
    assert nyc_parks.parse_clock("7:30 am") == "07:30"
    assert nyc_parks.parse_clock("12:00 pm") == "12:00"
    assert nyc_parks.parse_clock("12:15 am") == "00:15"
    assert nyc_parks.parse_clock("0:00 am") == "00:00"
    assert nyc_parks.parse_clock("1:05 pm") == "13:05"
    assert nyc_parks.parse_clock("TBD") is None
    assert nyc_parks.parse_clock(None) is None


def test_extract_locates_boroughs_and_drops_events_outside_manhattan_and_brooklyn():
    payload = {
        "events": [
            make_event("1", "M029"),
            make_event("2", "X092"),
            make_event("3", "", coordinates="40.6602, -73.9690"),
            make_event("4", "", coordinates="40.7433, -73.9196"),
            make_event("5", "", coordinates=""),
        ]
    }
    records = nyc_parks.extract(payload, "2026-11-23T21:00:00-05:00")
    located = {}
    for record in records:
        located[record.source_id] = (record.borough, record.details["borough_source"])
    assert located == {
        "1": ("manhattan", "park_id"),
        "3": ("brooklyn", "coordinates"),
        "5": (None, None),
    }


def test_record_fields():
    payload = {"events": [make_event("1", "M029", "40.1, -73.1; 40.2, -73.2")]}
    record = nyc_parks.extract(payload, "2026-11-23T21:00:00-05:00")[0]
    assert record.start == "2026-11-24T07:30"
    assert record.end == "2026-11-24T08:30"
    assert record.lat == 40.1
    assert record.lon == -73.1
    assert record.category_hint == "Fitness"
    assert record.tags == ["Fitness", "Outdoor Fitness"]
    assert record.description == "Join us on Saturdays! This class meets at the garden."
    assert "contact_phone" not in record.details
