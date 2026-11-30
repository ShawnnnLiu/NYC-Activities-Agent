"""Hand-curated venues, opening hours, discount rules, and travel times.

The curated files live in data/curated/ and are checked by a person against each venue's or
program's own page. Every row carries a source_url and a verified_at date.

venues.csv is staged like any other source, so its venues get embeddings:
    python -m planner.ingest.run --source curated
The hours, discount rules, and travel times need no embedding, so the load reads them directly:
    python -m planner.ingest.load
"""

import csv
from typing import get_args

from planner import config
from planner.ingest.records import StagedRecord
from planner.models import CATEGORIES, EligibilityFlag

SOURCE = "curated"
VENUES_FILE = "venues.csv"
HOURS_FILE = "venue_hours.csv"
DISCOUNTS_FILE = "discount_rules.csv"
TRAVEL_FILE = "travel_times.csv"

VENUE_FIELDS = [
    "source_id", "name", "category", "summary", "address", "lat", "lon", "admission_cents",
    "visit_min", "min_age", "url", "source_url", "verified_at",
]
HOURS_FIELDS = ["venue_source_id", "weekday", "open", "close", "source_url", "verified_at"]
DISCOUNT_FIELDS = [
    "venue_source_id", "program", "label", "requires_flag", "price_type", "value", "weekdays", "start",
    "end", "valid_from", "valid_to", "needs_advance_step", "advance_step", "source_url", "verified_at", "notes",
]
TRAVEL_FIELDS = [
    "origin_id", "dest_id", "period", "walk_min", "transit_min", "transit_fare_cents", "source", "computed_at",
]
PRICE_TYPES = {"free", "fixed", "percent_off", "amount_off", "pay_what_you_wish"}
FLAGS = set(get_args(EligibilityFlag))
PERIODS = {"day", "late"}


class CuratedError(ValueError):
    pass


def read_rows(path, expected_fields, required=True):
    """Read a curated CSV, checking its header and the provenance of every row."""
    if not path.exists():
        if required:
            raise CuratedError(f"{path} is missing")
        return []
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != expected_fields:
            raise CuratedError(f"{path.name} must have the columns {expected_fields}, found {reader.fieldnames}")
        rows = []
        for line_number, row in enumerate(reader, start=2):
            row = {key: (value or "").strip() for key, value in row.items()}
            row["_line"] = line_number
            rows.append(row)
    return rows


def where(path_name, row):
    return f"{path_name} line {row['_line']}"


def require_provenance(path_name, row):
    if not row.get("source_url") or not row.get("verified_at"):
        raise CuratedError(f"{where(path_name, row)} has no source_url or verified_at")


def optional_int(path_name, row, field):
    text = row[field]
    if text == "":
        return None
    try:
        return int(text)
    except ValueError:
        raise CuratedError(f"{where(path_name, row)}: {field} must be a whole number, found {text!r}")


def optional_float(path_name, row, field):
    text = row[field]
    if text == "":
        return None
    try:
        return float(text)
    except ValueError:
        raise CuratedError(f"{where(path_name, row)}: {field} must be a number, found {text!r}")


def clock_minutes(path_name, row, field):
    """Turn HH:MM into minutes from midnight. Hours above 23 mean after midnight, such as 25:00."""
    text = row[field]
    if text == "":
        return None
    hours, separator, minutes = text.partition(":")
    if separator != ":" or not hours.isdigit() or not minutes.isdigit() or int(minutes) > 59:
        raise CuratedError(f"{where(path_name, row)}: {field} must be HH:MM, found {text!r}")
    return int(hours) * 60 + int(minutes)


def parse_venue(row):
    name = VENUES_FILE
    require_provenance(name, row)
    if not row["source_id"] or not row["name"]:
        raise CuratedError(f"{where(name, row)} needs a source_id and a name")
    if row["category"] not in CATEGORIES:
        raise CuratedError(f"{where(name, row)}: unknown category {row['category']!r}")
    venue = {
        "source_id": row["source_id"],
        "name": row["name"],
        "category": row["category"],
        "summary": row["summary"],
        "address": row["address"],
        "lat": optional_float(name, row, "lat"),
        "lon": optional_float(name, row, "lon"),
        "admission_cents": optional_int(name, row, "admission_cents"),
        "visit_min": optional_int(name, row, "visit_min"),
        "min_age": optional_int(name, row, "min_age"),
        "url": row["url"] or None,
        "source_url": row["source_url"],
        "verified_at": row["verified_at"],
    }
    if venue["lat"] is None or venue["lon"] is None:
        raise CuratedError(f"{where(name, row)} needs lat and lon, so it can be placed in a neighborhood")
    if venue["visit_min"] is None or venue["visit_min"] <= 0:
        raise CuratedError(f"{where(name, row)} needs a positive visit_min")
    if venue["admission_cents"] is not None and venue["admission_cents"] < 0:
        raise CuratedError(f"{where(name, row)}: admission_cents cannot be negative")
    return venue


def read_venues(curated_dir=None):
    if curated_dir is None:
        curated_dir = config.CURATED_DIR
    venues = []
    seen = set()
    for row in read_rows(curated_dir / VENUES_FILE, VENUE_FIELDS):
        venue = parse_venue(row)
        if venue["source_id"] in seen:
            raise CuratedError(f"{where(VENUES_FILE, row)}: duplicate source_id {venue['source_id']!r}")
        seen.add(venue["source_id"])
        venues.append(venue)
    return venues


def read_hours(curated_dir, venue_ids):
    hours = []
    seen = set()
    for row in read_rows(curated_dir / HOURS_FILE, HOURS_FIELDS, required=False):
        require_provenance(HOURS_FILE, row)
        venue_source_id = row["venue_source_id"]
        if venue_source_id not in venue_ids:
            raise CuratedError(f"{where(HOURS_FILE, row)}: unknown venue {venue_source_id!r}")
        weekday = optional_int(HOURS_FILE, row, "weekday")
        if weekday is None or not 0 <= weekday <= 6:
            raise CuratedError(f"{where(HOURS_FILE, row)}: weekday must be 0 (Monday) to 6 (Sunday)")
        open_min = clock_minutes(HOURS_FILE, row, "open")
        close_min = clock_minutes(HOURS_FILE, row, "close")
        if open_min is None or close_min is None or close_min <= open_min:
            raise CuratedError(f"{where(HOURS_FILE, row)}: close must be after open")
        if (venue_source_id, weekday) in seen:
            raise CuratedError(f"{where(HOURS_FILE, row)}: a second row for the same venue and weekday")
        seen.add((venue_source_id, weekday))
        hours.append({
            "venue_id": venue_ids[venue_source_id],
            "weekday": weekday,
            "open_min": open_min,
            "close_min": close_min,
        })
    return hours


def parse_weekdays(row):
    text = row["weekdays"]
    if text == "":
        return None
    days = []
    for part in text.split(","):
        part = part.strip()
        if not part.isdigit() or not 0 <= int(part) <= 6:
            raise CuratedError(f"{where(DISCOUNTS_FILE, row)}: weekdays must be digits 0 to 6, found {text!r}")
        days.append(str(int(part)))
    return ",".join(sorted(set(days)))


def check_discount_value(row, price_type, value):
    if price_type == "free" and value is not None:
        raise CuratedError(f"{where(DISCOUNTS_FILE, row)}: a free rule has no value")
    if price_type in {"fixed", "amount_off", "pay_what_you_wish"} and (value is None or value < 0):
        raise CuratedError(f"{where(DISCOUNTS_FILE, row)}: {price_type} needs a value in cents")
    if price_type == "percent_off" and (value is None or not 1 <= value <= 100):
        raise CuratedError(f"{where(DISCOUNTS_FILE, row)}: percent_off needs a value from 1 to 100")


def read_discounts(curated_dir, venue_ids):
    rules = []
    for row in read_rows(curated_dir / DISCOUNTS_FILE, DISCOUNT_FIELDS, required=False):
        require_provenance(DISCOUNTS_FILE, row)
        venue_source_id = row["venue_source_id"]
        if venue_source_id not in venue_ids:
            raise CuratedError(f"{where(DISCOUNTS_FILE, row)}: unknown venue {venue_source_id!r}")
        if not row["program"] or not row["label"]:
            raise CuratedError(f"{where(DISCOUNTS_FILE, row)} needs a program and a label")
        requires_flag = row["requires_flag"] or None
        if requires_flag is not None and requires_flag not in FLAGS:
            raise CuratedError(f"{where(DISCOUNTS_FILE, row)}: unknown flag {requires_flag!r}, expected one of {sorted(FLAGS)}")
        price_type = row["price_type"]
        if price_type not in PRICE_TYPES:
            raise CuratedError(f"{where(DISCOUNTS_FILE, row)}: unknown price_type {price_type!r}")
        value = optional_int(DISCOUNTS_FILE, row, "value")
        check_discount_value(row, price_type, value)
        needs_advance_step = optional_int(DISCOUNTS_FILE, row, "needs_advance_step") or 0
        if needs_advance_step not in (0, 1):
            raise CuratedError(f"{where(DISCOUNTS_FILE, row)}: needs_advance_step must be 0 or 1")
        if needs_advance_step == 1 and not row["advance_step"]:
            raise CuratedError(f"{where(DISCOUNTS_FILE, row)}: say what the advance step is")
        start_min = clock_minutes(DISCOUNTS_FILE, row, "start")
        end_min = clock_minutes(DISCOUNTS_FILE, row, "end")
        if (start_min is None) != (end_min is None) or (start_min is not None and end_min <= start_min):
            raise CuratedError(f"{where(DISCOUNTS_FILE, row)}: give both start and end, with end after start")
        rules.append({
            "venue_id": venue_ids[venue_source_id],
            "program": row["program"],
            "label": row["label"],
            "requires_flag": requires_flag,
            "price_type": price_type,
            "value": value,
            "weekdays": parse_weekdays(row),
            "start_min": start_min,
            "end_min": end_min,
            "valid_from": row["valid_from"] or None,
            "valid_to": row["valid_to"] or None,
            "needs_advance_step": needs_advance_step,
            "advance_step": row["advance_step"] or None,
            "source_url": row["source_url"],
            "verified_at": row["verified_at"],
            "notes": row["notes"] or None,
        })
    return rules


def read_travel_times(curated_dir, neighborhood_ids):
    rows = []
    for row in read_rows(curated_dir / TRAVEL_FILE, TRAVEL_FIELDS, required=False):
        if row["origin_id"] not in neighborhood_ids or row["dest_id"] not in neighborhood_ids:
            raise CuratedError(f"{where(TRAVEL_FILE, row)}: unknown neighborhood")
        if row["period"] not in PERIODS:
            raise CuratedError(f"{where(TRAVEL_FILE, row)}: period must be day or late")
        transit_min = optional_int(TRAVEL_FILE, row, "transit_min")
        fare = optional_int(TRAVEL_FILE, row, "transit_fare_cents")
        if transit_min is None or transit_min <= 0 or fare is None or fare < 0:
            raise CuratedError(f"{where(TRAVEL_FILE, row)} needs a positive transit_min and a fare")
        if not row["source"] or not row["computed_at"]:
            raise CuratedError(f"{where(TRAVEL_FILE, row)} needs a source and computed_at")
        rows.append({
            "origin_id": row["origin_id"],
            "dest_id": row["dest_id"],
            "period": row["period"],
            "walk_min": optional_int(TRAVEL_FILE, row, "walk_min"),
            "transit_min": transit_min,
            "transit_fare_cents": fare,
            "source": row["source"],
            "computed_at": row["computed_at"],
        })
    return rows


# --- staging interface, used by planner.ingest.run ---

def fetch():
    """The "fetch" of a curated source is reading and validating its file."""
    return read_venues()


def staged_details(venue):
    return {
        "admission_cents": venue["admission_cents"],
        "visit_min": venue["visit_min"],
        "min_age": venue["min_age"],
        "verified_at": venue["verified_at"],
    }


def extract(payload, fetched_at):
    records = []
    for venue in payload:
        records.append(StagedRecord(
            record_id=SOURCE + ":" + venue["source_id"],
            source=SOURCE,
            source_id=venue["source_id"],
            kind="venue",
            title=venue["name"],
            description=venue["summary"],
            category_hint=venue["category"],
            tags=[],
            location_text=venue["address"],
            lat=venue["lat"],
            lon=venue["lon"],
            borough=None,
            area_hint=None,
            start=None,
            end=None,
            url=venue["url"],
            source_url=venue["source_url"],
            fetched_at=fetched_at,
            details=staged_details(venue),
        ))
    return records


def check_staging_is_current(venues, staged_records):
    """Stop a load that would pair a changed venues.csv with old staged records and vectors."""
    staged_by_id = {}
    for record in staged_records:
        staged_by_id[record.source_id] = record
    for venue in venues:
        record = staged_by_id.get(venue["source_id"])
        if (
            record is None
            or record.title != venue["name"]
            or record.description != venue["summary"]
            or record.category_hint != venue["category"]
            or record.location_text != venue["address"]
            or record.lat != venue["lat"]
            or record.lon != venue["lon"]
            or record.url != venue["url"]
            or record.source_url != venue["source_url"]
            or record.details != staged_details(venue)
        ):
            raise CuratedError(
                f"data/curated/{VENUES_FILE} changed since it was staged ({venue['source_id']}). "
                "Run: python -m planner.ingest.run --source curated"
            )
    if len(staged_by_id) != len(venues):
        raise CuratedError(
            f"data/curated/{VENUES_FILE} and the curated staging differ in their venues. "
            "Run: python -m planner.ingest.run --source curated"
        )
