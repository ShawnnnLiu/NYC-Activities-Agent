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


def test_extract_drops_cancelled_events():
    cancelled = make_event("1", "M029")
    cancelled["title"] = "CANCELED: Forest Fitness"
    british_spelling = make_event("2", "M029")
    british_spelling["title"] = "Cancelled: Forest Fitness"
    mentions_cancelling = make_event("3", "M029")
    mentions_cancelling["description"] = "Class will be cancelled if temperatures fall below 35F."
    payload = {"events": [cancelled, british_spelling, mentions_cancelling]}
    records = nyc_parks.extract(payload, "2026-11-23T21:00:00-05:00")
    kept_ids = []
    for record in records:
        kept_ids.append(record.source_id)
    assert kept_ids == ["3"]


def test_extract_drops_online_events():
    online = make_event("1", "M029")
    online["categories"] = "Fitness | Virtual/Online Events"
    payload = {"events": [online, make_event("2", "M029")]}
    records = nyc_parks.extract(payload, "2026-11-23T21:00:00-05:00")
    kept_ids = []
    for record in records:
        kept_ids.append(record.source_id)
    assert kept_ids == ["2"]


def test_parks_images_are_kept_over_https_and_blank_ones_are_dropped():
    with_image = make_event("1", "M029")
    with_image["image"] = "http://www.nycgovparks.org/common_images/events/abc.png"
    blank = make_event("2", "M029")
    blank["image"] = ""
    records = nyc_parks.extract({"events": [with_image, blank]}, "2026-11-23T21:00:00-05:00")
    assert records[0].image_url == "https://www.nycgovparks.org/common_images/events/abc.png"
    assert records[1].image_url is None
