from planner.ingest import wikivoyage

DISTRICT_TEXT = """
==See==
===Museums===
* {{see
| name=Frick Collection | url=https://www.frick.org/ | address=1 E 70th St
| lat=40.7712 | long=-73.9672 | directions=at 5th Ave; {{NYCS|6}}
| hours=Wed-Sun 11AM-6PM | price=$30/adult, $17/student
| wikidata=Q682827 | lastedit=2025-04-28
| content=Old master paintings in a [[Gilded Age]] mansion.
}}
* {{listing|type=see| name=Small Gallery | content=Prints.}}
* {{see| name= | content=No name, so skipped.}}
==Do==
* {{do| name=Walk the High Line | content=An elevated park.}}
==Eat==
* {{eat| name=Some Diner | content=Not an activity.}}
"""

BOROUGH_TEXT = """
==See==
* {{see| name=Frick Collection | wikidata=Q682827 | content=Listed again on the borough page.}}
* {{see| name=Brooklyn Bridge | content=A bridge.}}
"""


def make_payload():
    district_page = {
        "pageid": 1,
        "title": "Manhattan/Upper East Side",
        "revid": 111,
        "timestamp": "2026-11-15T05:47:54Z",
        "wikitext": DISTRICT_TEXT,
    }
    borough_page = {
        "pageid": 2,
        "title": "Manhattan",
        "revid": 222,
        "timestamp": "2026-11-01T00:00:00Z",
        "wikitext": BOROUGH_TEXT,
    }
    return {"pages": [district_page, borough_page]}


def records_by_title():
    records = wikivoyage.extract(make_payload(), "2026-11-23T21:00:00-05:00")
    by_title = {}
    for record in records:
        by_title[record.title] = record
    return by_title


def test_extracts_see_and_do_listings_only():
    titles = set(records_by_title())
    assert titles == {"Frick Collection", "Small Gallery", "Walk the High Line", "Brooklyn Bridge"}


def test_listing_fields_are_parsed_and_cleaned():
    frick = records_by_title()["Frick Collection"]
    assert frick.record_id == "wikivoyage:Q682827"
    assert frick.description == "Old master paintings in a Gilded Age mansion."
    assert frick.category_hint == "Museums"
    assert frick.lat == 40.7712
    assert frick.lon == -73.9672
    assert frick.borough == "manhattan"
    assert frick.area_hint == "Upper East Side"
    assert frick.url == "https://www.frick.org/"
    assert frick.details["price_text"] == "$30/adult, $17/student"
    assert frick.details["hours_text"] == "Wed-Sun 11AM-6PM"
    assert frick.details["lastedit"] == "2025-04-28"
    assert frick.source_url.endswith("title=Manhattan/Upper_East_Side&oldid=111")


def test_district_listing_wins_over_borough_duplicate():
    frick = records_by_title()["Frick Collection"]
    assert frick.details["page_title"] == "Manhattan/Upper East Side"


def test_section_heading_is_used_without_subsection():
    walk = records_by_title()["Walk the High Line"]
    assert walk.category_hint == "Do"
    assert walk.details["listing_type"] == "do"


def test_borough_page_has_no_area():
    bridge = records_by_title()["Brooklyn Bridge"]
    assert bridge.borough == "manhattan"
    assert bridge.area_hint is None
    assert bridge.record_id == "wikivoyage:manhattan:brooklyn-bridge"
