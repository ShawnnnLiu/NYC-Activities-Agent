from datetime import datetime, timedelta

from planner.ingest.http import get_json
from planner.ingest.normalize import clean_text
from planner.ingest.records import StagedRecord, assign_unique_ids

SOURCE = "nyc_permitted_events"
DATASET_URL = "https://data.cityofnewyork.us/resource/tvpp-9vvx.json"
PAGE_SIZE = 10000
KEPT_BOROUGHS = {"Manhattan": "manhattan", "Brooklyn": "brooklyn"}
KEPT_EVENT_TYPES = {
    "Farmers Market",
    "Plaza Event",
    "Plaza Partner Event",
    "Open Street Partner Event",
    "Parade",
    "Block Party",
    "Concert",
    "Open Culture",
    "Public Program/Exhibitions",
}
LONGEST_KEPT_SPAN = timedelta(hours=24)


def fetch():
    rows = []
    offset = 0
    while True:
        params = {"$limit": PAGE_SIZE, "$offset": offset, "$order": ":id"}
        page = get_json(DATASET_URL, params)
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            return {"rows": rows}
        offset = offset + PAGE_SIZE


def minute_precision(timestamp):
    if not timestamp:
        return None
    return timestamp[:16]


def spans_more_than_a_day(row):
    start = minute_precision(row.get("start_date_time"))
    end = minute_precision(row.get("end_date_time"))
    if start is None or end is None:
        return False
    span = datetime.fromisoformat(end) - datetime.fromisoformat(start)
    return span > LONGEST_KEPT_SPAN


def is_kept(row, fetch_date):
    if row.get("event_borough") not in KEPT_BOROUGHS:
        return False
    if row.get("event_type") not in KEPT_EVENT_TYPES:
        return False
    if spans_more_than_a_day(row):
        return False
    end = row.get("end_date_time") or row.get("start_date_time") or ""
    return end[:10] >= fetch_date


def build_record(row, fetched_at):
    start = minute_precision(row.get("start_date_time"))
    source_id = str(row["event_id"]) + ":" + (start or "")
    details = {
        "event_id": row["event_id"],
        "event_agency": row.get("event_agency"),
        "community_board": row.get("community_board"),
        "street_closure_type": row.get("street_closure_type"),
    }
    return StagedRecord(
        record_id=SOURCE + ":" + source_id,
        source=SOURCE,
        source_id=source_id,
        kind="event",
        title=clean_text(row.get("event_name")),
        description="",
        category_hint=row.get("event_type") or "",
        tags=[],
        location_text=clean_text(row.get("event_location")),
        lat=None,
        lon=None,
        borough=KEPT_BOROUGHS[row["event_borough"]],
        area_hint=None,
        start=start,
        end=minute_precision(row.get("end_date_time")),
        url=None,
        source_url=DATASET_URL + "?event_id=" + str(row["event_id"]),
        fetched_at=fetched_at,
        details=details,
    )


def extract(payload, fetched_at):
    fetch_date = fetched_at[:10]
    records = []
    for row in payload["rows"]:
        if not is_kept(row, fetch_date):
            continue
        record = build_record(row, fetched_at)
        if record.title == "":
            continue
        records.append(record)
    return assign_unique_ids(records)
