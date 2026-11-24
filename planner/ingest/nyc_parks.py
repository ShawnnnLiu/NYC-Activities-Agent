import re

from planner.ingest.districts import borough_at
from planner.ingest.http import get_json
from planner.ingest.normalize import clean_text, parse_float, web_url
from planner.ingest.records import StagedRecord, assign_unique_ids

SOURCE = "nyc_parks"
FEED_URL = "https://www.nycgovparks.org/xml/events_300_rss.json"
BOROUGH_BY_PARK_ID_PREFIX = {
    "M": "manhattan",
    "B": "brooklyn",
    "X": "bronx",
    "Q": "queens",
    "R": "staten_island",
}
KEPT_BOROUGHS = {"manhattan", "brooklyn"}
CLOCK = re.compile(r"(\d{1,2}):(\d{2})\s*(am|pm)")
CANCELLED_TITLE = re.compile(r"^\s*cancell?ed\b", re.IGNORECASE)
ONLINE_CATEGORY = "Virtual/Online Events"
PARKS_IMAGE_HTTP = "http://www.nycgovparks.org/"
PARKS_IMAGE_HTTPS = "https://www.nycgovparks.org/"


def fetch():
    return {"events": get_json(FEED_URL)}


def parse_clock(value):
    if not value:
        return None
    match = CLOCK.fullmatch(value.strip().lower())
    if match is None:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2))
    meridiem = match.group(3)
    if hour == 12:
        hour = 0
    if meridiem == "pm":
        hour = hour + 12
    return f"{hour:02d}:{minute:02d}"


def combine_date_and_clock(date_text, clock_text):
    clock = parse_clock(clock_text)
    if not date_text or clock is None:
        return None
    return date_text + "T" + clock


def split_list(value, separator):
    items = []
    if not value:
        return items
    for part in value.split(separator):
        cleaned = clean_text(part)
        if cleaned:
            items.append(cleaned)
    return items


def borough_from_park_ids(park_ids):
    if not park_ids:
        return None
    first_letter = park_ids[0][0].upper()
    return BOROUGH_BY_PARK_ID_PREFIX.get(first_letter)


def first_coordinates(value):
    if not value:
        return None, None
    first_pair = value.split(";")[0]
    parts = first_pair.split(",")
    if len(parts) != 2:
        return None, None
    return parse_float(parts[0]), parse_float(parts[1])


def locate_borough(park_ids, lat, lon):
    borough = borough_from_park_ids(park_ids)
    if borough is not None:
        return borough, "park_id"
    borough = borough_at(lat, lon)
    if borough is not None:
        return borough, "coordinates"
    return None, None


def image_url(value):
    url = web_url(value)
    if url is not None and url.startswith(PARKS_IMAGE_HTTP):
        url = PARKS_IMAGE_HTTPS + url[len(PARKS_IMAGE_HTTP):]
    return url


def is_cancelled(event):
    title = event.get("title") or ""
    return CANCELLED_TITLE.match(title) is not None


def build_record(event, fetched_at):
    park_ids = split_list(event.get("parkids"), ",")
    lat, lon = first_coordinates(event.get("coordinates"))
    borough, borough_source = locate_borough(park_ids, lat, lon)
    if borough is not None and borough not in KEPT_BOROUGHS:
        return None
    categories = split_list(event.get("categories"), "|")
    if ONLINE_CATEGORY in categories:
        return None
    category_hint = categories[0] if categories else ""
    details = {
        "park_ids": park_ids,
        "park_names": clean_text(event.get("parknames")),
        "registration_url": event.get("registration_url") or None,
        "start_time_text": event.get("starttime"),
        "end_time_text": event.get("endtime"),
        "borough_source": borough_source,
    }
    guid = str(event["guid"])
    return StagedRecord(
        record_id=SOURCE + ":" + guid,
        source=SOURCE,
        source_id=guid,
        kind="event",
        title=clean_text(event.get("title")),
        description=clean_text(event.get("description")),
        category_hint=category_hint,
        tags=categories,
        location_text=clean_text(event.get("location")),
        lat=lat,
        lon=lon,
        borough=borough,
        area_hint=None,
        start=combine_date_and_clock(event.get("startdate"), event.get("starttime")),
        end=combine_date_and_clock(event.get("enddate"), event.get("endtime")),
        url=event.get("link") or None,
        source_url=event.get("link") or FEED_URL,
        fetched_at=fetched_at,
        details=details,
        image_url=image_url(event.get("image")),
    )


def extract(payload, fetched_at):
    records = []
    for event in payload["events"]:
        if is_cancelled(event):
            continue
        record = build_record(event, fetched_at)
        if record is None or record.title == "":
            continue
        records.append(record)
    return assign_unique_ids(records)
