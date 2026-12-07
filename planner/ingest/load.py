import argparse
import csv
import json
import re
import sqlite3
import sys
from datetime import datetime, time, timedelta
from pathlib import Path

import numpy as np

from planner import config, db
from planner.embeddings import vector_to_blob
from planner.ingest.categories import map_category
from planner.ingest.districts import district_at, district_centroids, district_code
from planner.ingest.normalize import slugify
from planner.ingest.prices import (
    parse_exceptions,
    parse_range,
    parse_weekdays,
    parse_weekly_hours,
    stated_free,
)
from planner.ingest.records import StagedRecord, read_records
from planner.models import CATEGORIES

TITLE_LIMIT = 120
SUMMARY_LIMIT = 300
PLAN_DAY_START_MIN = 5 * 60
MINUTES_PER_DAY = 24 * 60
DEFAULT_EVENT_MIN = 120
DROP_IN_SPAN_MIN = 180
DROP_IN_VISIT_MIN = 60
NIGHTLIFE_MIN_AGE = 21
SOURCE_PRIORITY = ["curated", "ticketmaster", "nyc_parks", "nyc_permitted_events"]
FILLABLE_EVENT_FIELDS = ["summary", "lat", "lon", "list_price_cents", "price_max_cents", "price_note", "image_url"]
BOARD_NUMBER = re.compile(r"\d+")

NEIGHBORHOOD_COLUMNS = ["id", "district", "name", "borough", "lat", "lon", "source_url", "verified_at"]
ALIAS_COLUMNS = ["alias", "neighborhood_id", "source_url", "verified_at"]
VENUE_COLUMNS = [
    "source", "source_id", "name", "summary", "address", "lat", "lon", "neighborhood_id", "category",
    "visitable", "visit_min", "admission_cents", "min_age", "url", "image_url", "source_url", "fetched_at",
    "verified_at", "embedding", "fees_cents", "price_basis", "price_check_text", "hours_valid_from", "hours_valid_to",
]
CURATED_SOURCE = "curated"
TRAVEL_FILE = "travel_times.csv"
TRAVEL_COLUMNS = [
    "origin_id", "dest_id", "period", "walk_min", "transit_min", "transit_fare_cents", "source", "computed_at",
]
TRAVEL_PERIODS = {"day", "late"}
RULE_COLUMNS = [
    "venue_id", "program", "label", "requires_flag", "price_type", "value", "weekdays", "start_min", "end_min",
    "valid_from", "valid_to", "needs_advance_step", "advance_step", "source_url", "verified_at", "notes",
]
EVENT_COLUMNS = [
    "source", "source_event_id", "title", "summary", "category", "tags", "location_text", "lat", "lon",
    "neighborhood_id", "date", "start_min", "end_min", "end_estimated", "sold_out", "drop_in", "visit_min",
    "list_price_cents", "price_max_cents", "price_note", "price_basis", "min_age", "image_url", "source_url",
    "fetched_at", "dedupe_key", "embedding",
]
ORGANIZER_EVENT_SOURCES = {"dumbo_events", "curated_events", "petes_events"}


class Skip(Exception):
    pass


def truncate(text, limit):
    if text is None or len(text) <= limit:
        return text
    cut = text[:limit - 3]
    last_space = cut.rfind(" ")
    if last_space > limit // 2:
        cut = cut[:last_space]
    return cut.rstrip(" ,;:.") + "..."


def read_curated_rows(path):
    rows = []
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if not row.get("source_url") or not row.get("verified_at"):
                raise ValueError(f"{path.name} has a row without source_url and verified_at: {row}")
            rows.append(row)
    return rows


def neighborhood_rows(curated_dir):
    centroids = district_centroids()
    rows = []
    for row in read_curated_rows(curated_dir / "neighborhoods.csv"):
        district = int(row["district"])
        lat, lon = centroids[district]
        rows.append({
            "id": row["id"],
            "district": district,
            "name": row["name"],
            "borough": row["borough"],
            "lat": lat,
            "lon": lon,
            "source_url": row["source_url"],
            "verified_at": row["verified_at"],
        })
    return rows


def alias_rows(curated_dir):
    rows = []
    for row in read_curated_rows(curated_dir / "place_aliases.csv"):
        rows.append({
            "alias": row["alias"].strip().lower(),
            "neighborhood_id": row["neighborhood_id"],
            "source_url": row["source_url"],
            "verified_at": row["verified_at"],
        })
    return rows


def first_board_number(community_board):
    if not community_board:
        return None
    match = BOARD_NUMBER.search(community_board)
    if match is None:
        return None
    return int(match.group(0))


def locate(record, neighborhood_by_district):
    district = district_at(record.lat, record.lon)
    if district is None and record.borough is not None:
        board_number = first_board_number(record.details.get("community_board"))
        if board_number is not None:
            district = district_code(record.borough, board_number)
    if district is None:
        raise Skip("unplaced")
    neighborhood_id = neighborhood_by_district.get(district)
    if neighborhood_id is None:
        raise Skip("outside_area")
    return neighborhood_id


def plan_date_and_start(timestamp):
    moment = datetime.fromisoformat(timestamp)
    plan_date = moment.date()
    start_min = moment.hour * 60 + moment.minute
    if start_min < PLAN_DAY_START_MIN:
        plan_date = plan_date - timedelta(days=1)
        start_min = start_min + MINUTES_PER_DAY
    return plan_date, start_min


def minutes_after_plan_midnight(timestamp, plan_date):
    moment = datetime.fromisoformat(timestamp)
    midnight = datetime.combine(plan_date, time())
    return int((moment - midnight).total_seconds() // 60)


def event_times(record):
    if not record.start:
        raise Skip("no_start_time")
    plan_date, start_min = plan_date_and_start(record.start)
    if record.end:
        end_min = minutes_after_plan_midnight(record.end, plan_date)
        end_estimated = 0
    else:
        end_min = start_min + DEFAULT_EVENT_MIN
        end_estimated = 1
    if end_min <= start_min:
        raise Skip("end_before_start")
    return plan_date, start_min, end_min, end_estimated


def dedupe_key(title, plan_date, start_min, neighborhood_id):
    start_hour = start_min // 60
    return slugify(title) + "|" + plan_date.isoformat() + "|" + str(start_hour) + "|" + neighborhood_id


def stated_price(description):
    """An event is free only when its own listing says so. Otherwise its price stays unknown."""
    words = stated_free(description)
    if words is None:
        return None, None
    return 0, "The listing says: \"" + words + "\""


def minimum_age(category):
    if category == "nightlife":
        return NIGHTLIFE_MIN_AGE
    return None


def event_row(record, vector, neighborhood_by_district, embedding=None):
    neighborhood_id = locate(record, neighborhood_by_district)
    plan_date, start_min, end_min, end_estimated = event_times(record)
    category = map_category(record)
    span_min = end_min - start_min
    drop_in = 0
    visit_min = None
    if span_min > DROP_IN_SPAN_MIN:
        drop_in = 1
        visit_min = DROP_IN_VISIT_MIN
    if record.source == "curated_events":
        visit_min = record.details.get("visit_min")
        drop_in = int(visit_min is not None)
    title = truncate(record.title, TITLE_LIMIT)
    list_price_cents, price_basis = stated_price(record.description)
    if record.source == "dumbo_events" and record.details.get("free"):
        list_price_cents, price_basis = 0, "Free admission listed by the DUMBO Improvement District"
    if record.source in {"curated_events", "petes_events"} and record.details.get("free"):
        list_price_cents, price_basis = 0, "Free admission listed by the organizer"
    if record.source == "petes_events":
        end_estimated = 1
    return {
        "source": record.source,
        "source_event_id": record.source_id,
        "title": title,
        "summary": truncate(record.description, SUMMARY_LIMIT) or None,
        "category": category,
        "tags": json.dumps(record.tags, ensure_ascii=False),
        "location_text": record.location_text or None,
        "lat": record.lat,
        "lon": record.lon,
        "neighborhood_id": neighborhood_id,
        "date": plan_date.isoformat(),
        "start_min": start_min,
        "end_min": end_min,
        "end_estimated": end_estimated,
        "sold_out": int(bool(record.details.get("sold_out"))),
        "drop_in": drop_in,
        "visit_min": visit_min,
        "list_price_cents": list_price_cents,
        "price_max_cents": None,
        "price_note": record.details.get("price_note") if record.source in ORGANIZER_EVENT_SOURCES else None,
        "price_basis": price_basis,
        "min_age": record.details.get("min_age") if record.source == "petes_events" else minimum_age(category),
        "image_url": record.image_url,
        "source_url": record.source_url,
        "fetched_at": record.fetched_at,
        "dedupe_key": dedupe_key(title, plan_date, start_min, neighborhood_id),
        "embedding": embedding if embedding is not None else vector_to_blob(vector),
    }


def venue_row(record, vector, neighborhood_by_district):
    neighborhood_id = locate(record, neighborhood_by_district)
    category = map_category(record)
    return {
        "source": record.source,
        "source_id": record.source_id,
        "name": truncate(record.title, TITLE_LIMIT),
        "summary": truncate(record.description, SUMMARY_LIMIT) or None,
        "address": record.location_text or None,
        "lat": record.lat,
        "lon": record.lon,
        "neighborhood_id": neighborhood_id,
        "category": category,
        "visitable": 0,
        "visit_min": None,
        "admission_cents": None,
        "min_age": minimum_age(category),
        "url": record.url,
        "image_url": record.image_url,
        "source_url": record.source_url,
        "fetched_at": record.fetched_at,
        "verified_at": None,
        "embedding": vector_to_blob(vector),
        "fees_cents": 0,
        "price_basis": None,
        "price_check_text": None,
        "hours_valid_from": None,
        "hours_valid_to": None,
    }


def optional_int(value):
    if value is None or str(value).strip() == "":
        return None
    return int(value)


def optional_text(value):
    if value is None or str(value).strip() == "":
        return None
    return str(value).strip()


def not_embedded_yet():
    # Curated venues are embedded on first use and cached, so loading needs no key. A zero vector means "not embedded yet".
    return vector_to_blob(np.zeros(config.EMBED_DIMENSIONS, dtype=np.float32))


def curated_venue_row(row, neighborhood_by_district):
    lat = float(row["lat"])
    lon = float(row["lon"])
    neighborhood_id = neighborhood_by_district.get(district_at(lat, lon))
    if neighborhood_id is None:
        raise ValueError("venues.csv: " + row["slug"] + " is not inside Manhattan or Brooklyn")
    return {
        "source": CURATED_SOURCE,
        "source_id": row["slug"],
        "name": row["name"],
        "summary": optional_text(row["summary"]),
        "address": optional_text(row["address"]),
        "lat": lat,
        "lon": lon,
        "neighborhood_id": neighborhood_id,
        "category": row["category"],
        "visitable": 1,
        "visit_min": int(row["visit_min"]),
        "admission_cents": optional_int(row["admission_cents"]),
        "min_age": minimum_age(row["category"]),
        "url": optional_text(row["url"]),
        "image_url": None,
        "source_url": row["source_url"],
        "fetched_at": row["verified_at"],
        "verified_at": row["verified_at"],
        "embedding": not_embedded_yet(),
        "fees_cents": optional_int(row["fees_cents"]) or 0,
        "price_basis": optional_text(row["price_basis"]),
        "price_check_text": optional_text(row["price_check_text"]),
        "hours_valid_from": optional_text(row["hours_valid_from"]),
        "hours_valid_to": optional_text(row["hours_valid_to"]),
    }


def curated_venues(curated_dir, neighborhood_by_district):
    path = curated_dir / "venues.csv"
    if not path.exists():
        return [], {}
    rows = []
    schedule = {}
    for row in read_curated_rows(path):
        rows.append(curated_venue_row(row, neighborhood_by_district))
        schedule[row["slug"]] = (parse_weekly_hours(row["hours"]), parse_exceptions(row["hour_exceptions"]))
    return rows, schedule


def curated_events(curated_dir, neighborhood_by_district):
    path = curated_dir / "events.csv"
    if not path.exists():
        return None
    rows = []
    zero = not_embedded_yet()
    for raw in read_curated_rows(path):
        if raw["category"] not in CATEGORIES or not raw["source_url"].startswith("https://"):
            raise ValueError("Invalid category or source for curated event " + raw["slug"])
        record = StagedRecord(
            record_id="curated_events:" + raw["slug"], source="curated_events", source_id=raw["slug"],
            kind="event", title=raw["title"], description="", category_hint=raw["category"], tags=[],
            location_text=raw["address"], lat=None, lon=None, borough=raw["borough"], area_hint=None,
            start=raw["start"], end=raw["end"], url=raw["source_url"], source_url=raw["source_url"],
            fetched_at=datetime.fromisoformat(raw["verified_at"]).replace(tzinfo=config.NYC_TIMEZONE).isoformat(),
            details={"community_board": raw["community_board"], "visit_min": optional_int(raw["visit_min"]),
                     "free": raw["free"] == "yes", "price_note": raw["note"], "sold_out": raw.get("sold_out") == "yes"},
        )
        rows.append(event_row(record, None, neighborhood_by_district, embedding=zero))
    return rows


def rule_row(row):
    window = None
    if optional_text(row["start"]) and optional_text(row["end"]):
        window = parse_range(row["start"] + "-" + row["end"])
    weekdays = parse_weekdays(row["weekdays"])
    return {
        "venue_slug": row["venue_slug"],
        "program": row["program"],
        "label": row["label"],
        "requires_flag": optional_text(row["requires_flag"]),
        "price_type": row["price_type"],
        "value": optional_int(row["value"]),
        "weekdays": json.dumps(weekdays) if weekdays is not None else None,
        "start_min": window[0] if window else None,
        "end_min": window[1] if window else None,
        "valid_from": optional_text(row["valid_from"]),
        "valid_to": optional_text(row["valid_to"]),
        "needs_advance_step": int(row["needs_advance_step"] or 0),
        "advance_step": optional_text(row["advance_step"]),
        "source_url": row["source_url"],
        "verified_at": row["verified_at"],
        "notes": optional_text(row["notes"]),
    }


def curated_rules(curated_dir):
    path = curated_dir / "discount_rules.csv"
    if not path.exists():
        return []
    rules = []
    for row in read_curated_rows(path):
        rules.append(rule_row(row))
    return rules


def clear_curated_details(connection):
    for table in ("discount_rules", "venue_hour_exceptions", "venue_hours"):
        connection.execute(
            "DELETE FROM " + table + " WHERE venue_id IN (SELECT id FROM venues WHERE source = ?)",
            (CURATED_SOURCE,),
        )


def curated_venue_ids(connection):
    venue_ids = {}
    for row in connection.execute("SELECT id, source_id FROM venues WHERE source = ?", (CURATED_SOURCE,)):
        venue_ids[row["source_id"]] = row["id"]
    return venue_ids


def write_curated_details(connection, schedule, rules):
    venue_ids = curated_venue_ids(connection)
    for slug, (weekly, exceptions) in schedule.items():
        for weekday, (open_min, close_min) in weekly.items():
            connection.execute(
                "INSERT INTO venue_hours (venue_id, weekday, open_min, close_min) VALUES (?, ?, ?, ?)",
                (venue_ids[slug], weekday, open_min, close_min),
            )
        for day, times in exceptions.items():
            open_min, close_min = (None, None) if times is None else times
            connection.execute(
                "INSERT INTO venue_hour_exceptions (venue_id, date, open_min, close_min) VALUES (?, ?, ?, ?)",
                (venue_ids[slug], day, open_min, close_min),
            )
    statement = "INSERT INTO discount_rules (" + ", ".join(RULE_COLUMNS) + ") VALUES (" + placeholders(RULE_COLUMNS) + ")"
    for rule in rules:
        if rule["venue_slug"] not in venue_ids:
            raise ValueError("discount_rules.csv names an unknown venue: " + rule["venue_slug"])
        values = dict(rule)
        values["venue_id"] = venue_ids[rule["venue_slug"]]
        connection.execute(statement, values_in_order(values, RULE_COLUMNS))


def read_travel_times(curated_dir, neighborhood_ids):
    """Rows of travel_times.csv, written by planner.ingest.travel_table. The file is optional."""
    path = curated_dir / TRAVEL_FILE
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as handle:
        raw_rows = list(csv.DictReader(handle))
    rows = []
    for line_number, row in enumerate(raw_rows, start=2):
        where = TRAVEL_FILE + " line " + str(line_number)
        if row["origin_id"] not in neighborhood_ids or row["dest_id"] not in neighborhood_ids:
            raise ValueError(where + ": unknown neighborhood")
        if row["period"] not in TRAVEL_PERIODS:
            raise ValueError(where + ": period must be day or late")
        transit_min = optional_int(row["transit_min"])
        fare = optional_int(row["transit_fare_cents"])
        if transit_min is None or transit_min <= 0 or fare is None or fare < 0:
            raise ValueError(where + " needs a positive transit_min and a fare")
        if not optional_text(row["source"]) or not optional_text(row["computed_at"]):
            raise ValueError(where + " needs a source and computed_at")
        rows.append({
            "origin_id": row["origin_id"],
            "dest_id": row["dest_id"],
            "period": row["period"],
            "walk_min": optional_int(row["walk_min"]),
            "transit_min": transit_min,
            "transit_fare_cents": fare,
            "source": row["source"],
            "computed_at": row["computed_at"],
        })
    return rows


def load_travel_times(connection, curated_dir, neighborhoods):
    neighborhood_ids = set()
    for row in neighborhoods:
        neighborhood_ids.add(row["id"])
    rows = read_travel_times(curated_dir, neighborhood_ids)
    if rows:
        replace_all(connection, "travel_times", TRAVEL_COLUMNS, rows)
    return len(rows)


def read_staged_source(directory):
    records = read_records(directory / "records.jsonl")
    vectors = np.load(directory / "embeddings.npy")
    with open(directory / "manifest.json", encoding="utf-8") as handle:
        manifest = json.load(handle)
    if len(records) != len(vectors):
        raise ValueError(f"{directory} has {len(records)} records and {len(vectors)} vectors")
    if manifest["embedding_model"] != config.MODEL_EMBED or manifest["embedding_dimensions"] != config.EMBED_DIMENSIONS:
        raise ValueError(f"{directory} was embedded with a different model or size than the config")
    return records, vectors, manifest


def source_rank(source):
    if source in SOURCE_PRIORITY:
        return SOURCE_PRIORITY.index(source)
    return len(SOURCE_PRIORITY)


def priority_order(row):
    return (source_rank(row["source"]), row["source_event_id"])


def merge_duplicates(rows):
    groups = {}
    for row in rows:
        groups.setdefault(row["dedupe_key"], []).append(row)
    kept = []
    merged_away = []
    for group in groups.values():
        ordered = sorted(group, key=priority_order)
        winner = dict(ordered[0])
        for other in ordered[1:]:
            for field in FILLABLE_EVENT_FIELDS:
                if winner[field] is None and other[field] is not None:
                    winner[field] = other[field]
            merged_away.append(other)
        kept.append(winner)
    return kept, merged_away


def new_stats(source, manifest, staged_count):
    return {
        "source": source,
        "snapshot": manifest.get("snapshot"),
        "staged": staged_count,
        "inserted": 0,
        "updated": 0,
        "deleted": 0,
        "skipped": 0,
        "skipped_reasons": {},
    }


def count_skip(stats, reason):
    stats["skipped"] = stats["skipped"] + 1
    stats["skipped_reasons"][reason] = stats["skipped_reasons"].get(reason, 0) + 1


def build_rows(staging_dir, neighborhood_by_district):
    event_rows = []
    venue_rows_by_source = {}
    stats_by_source = {}
    for directory in sorted(staging_dir.iterdir()):
        if not (directory / "manifest.json").exists():
            continue
        records, vectors, manifest = read_staged_source(directory)
        source = manifest["source"]
        stats = new_stats(source, manifest, len(records))
        stats_by_source[source] = stats
        for index, record in enumerate(records):
            try:
                if record.kind == "event":
                    event_rows.append(event_row(record, vectors[index], neighborhood_by_district))
                else:
                    row = venue_row(record, vectors[index], neighborhood_by_district)
                    venue_rows_by_source.setdefault(source, []).append(row)
            except Skip as skip:
                count_skip(stats, str(skip))
    kept_events, merged_away = merge_duplicates(event_rows)
    for row in merged_away:
        count_skip(stats_by_source[row["source"]], "duplicate")
    event_rows_by_source = {}
    for row in kept_events:
        event_rows_by_source.setdefault(row["source"], []).append(row)
    return event_rows_by_source, venue_rows_by_source, stats_by_source


def placeholders(columns):
    return ", ".join(["?"] * len(columns))


def assignments(columns, value_template):
    parts = []
    for column in columns:
        parts.append(column + " = " + value_template.format(column=column))
    return ", ".join(parts)


def values_in_order(row, columns):
    values = []
    for column in columns:
        values.append(row[column])
    return values


def replace_all(connection, table, columns, rows):
    connection.execute(f"DELETE FROM {table}")
    statement = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders(columns)})"
    for row in rows:
        connection.execute(statement, values_in_order(row, columns))


def upsert_all(connection, table, columns, rows):
    key_column = columns[0]
    statement = (
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders(columns)}) "
        f"ON CONFLICT ({key_column}) DO UPDATE SET {assignments(columns[1:], 'excluded.{column}')}"
    )
    for row in rows:
        connection.execute(statement, values_in_order(row, columns))


def has_changed(stored, row, columns):
    for column in columns:
        if stored[column] != row[column]:
            return True
    return False


def sync_source(connection, table, id_column, columns, source, rows, stats):
    existing = {}
    for stored in connection.execute(f"SELECT * FROM {table} WHERE source = ?", (source,)):
        existing[stored[id_column]] = dict(stored)
    insert = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders(columns)})"
    update = f"UPDATE {table} SET {assignments(columns, '?')} WHERE id = ?"
    loaded_ids = set()
    for row in rows:
        values = values_in_order(row, columns)
        loaded_ids.add(row[id_column])
        stored = existing.get(row[id_column])
        if stored is None:
            connection.execute(insert, values)
            stats["inserted"] = stats["inserted"] + 1
        elif has_changed(stored, row, columns):
            connection.execute(update, values + [stored["id"]])
            stats["updated"] = stats["updated"] + 1
    for stored_id, stored in existing.items():
        if stored_id not in loaded_ids:
            connection.execute(f"DELETE FROM {table} WHERE id = ?", (stored["id"],))
            stats["deleted"] = stats["deleted"] + 1


def record_run(connection, stats, started_at, error=None):
    connection.execute(
        "INSERT INTO ingest_runs (source, started_at, finished_at, staged, inserted, updated, deleted, skipped, "
        "skipped_reasons, error, snapshot) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            stats["source"],
            started_at,
            config.now().isoformat(timespec="seconds"),
            stats["staged"],
            stats["inserted"],
            stats["updated"],
            stats["deleted"],
            stats["skipped"],
            json.dumps(stats["skipped_reasons"], sort_keys=True),
            error,
            stats["snapshot"],
        ),
    )


def load_store(connection, staging_dir=None, curated_dir=None):
    if staging_dir is None:
        staging_dir = config.STAGING_DIR
    if curated_dir is None:
        curated_dir = config.CURATED_DIR
    started_at = config.now().isoformat(timespec="seconds")
    db.create_schema(connection)
    neighborhoods = neighborhood_rows(curated_dir)
    aliases = alias_rows(curated_dir)
    neighborhood_by_district = {}
    for row in neighborhoods:
        neighborhood_by_district[row["district"]] = row["id"]
    event_rows_by_source, venue_rows_by_source, stats_by_source = build_rows(staging_dir, neighborhood_by_district)
    curated_rows, schedule = curated_venues(curated_dir, neighborhood_by_district)
    organizer_events = curated_events(curated_dir, neighborhood_by_district)
    if organizer_events is not None:
        event_rows_by_source["curated_events"] = organizer_events
        stats_by_source["curated_events"] = new_stats("curated_events", {}, len(organizer_events))
    rules = curated_rules(curated_dir)
    if curated_rows:
        stats_by_source[CURATED_SOURCE] = new_stats(CURATED_SOURCE, {}, len(curated_rows))
        venue_rows_by_source[CURATED_SOURCE] = curated_rows
    try:
        with connection:
            upsert_all(connection, "neighborhoods", NEIGHBORHOOD_COLUMNS, neighborhoods)
            replace_all(connection, "place_aliases", ALIAS_COLUMNS, aliases)
            clear_curated_details(connection)
            for source, stats in stats_by_source.items():
                venue_rows = venue_rows_by_source.get(source, [])
                event_rows = event_rows_by_source.get(source, [])
                sync_source(connection, "venues", "source_id", VENUE_COLUMNS, source, venue_rows, stats)
                sync_source(connection, "events", "source_event_id", EVENT_COLUMNS, source, event_rows, stats)
                record_run(connection, stats, started_at)
            write_curated_details(connection, schedule, rules)
            load_travel_times(connection, curated_dir, neighborhoods)
    except Exception as error:
        with connection:
            for stats in stats_by_source.values():
                record_run(connection, stats, started_at, error=repr(error))
        raise
    return list(stats_by_source.values())


def describe(stats):
    reasons = []
    for reason, count in sorted(stats["skipped_reasons"].items()):
        reasons.append(f"{reason} {count}")
    skipped = ", ".join(reasons) if reasons else "none"
    return (
        f"{stats['source']}: {stats['staged']} staged, {stats['inserted']} inserted, "
        f"{stats['updated']} updated, {stats['deleted']} deleted, skipped: {skipped}"
    )


def parse_arguments():
    parser = argparse.ArgumentParser(description="Load the staged records and curated files into the SQLite store.")
    parser.add_argument("--db", type=Path, default=config.DATABASE_PATH, help="Path to the store")
    return parser.parse_args()


def store_totals(connection):
    events = connection.execute("SELECT COUNT(*), MIN(date), MAX(date) FROM events").fetchone()
    venues = connection.execute("SELECT COUNT(*) FROM venues WHERE visitable = 1").fetchone()[0]
    return events[0], venues, events[1], events[2]


def main():
    arguments = parse_arguments()
    try:
        arguments.db.parent.mkdir(parents=True, exist_ok=True)
        connection = db.connect(arguments.db)
    except (OSError, sqlite3.Error) as error:
        print(f"Could not open the store at {arguments.db}: {error}", file=sys.stderr)
        return 1
    try:
        for stats in load_store(connection):
            print(describe(stats))
        events, venues, first_date, last_date = store_totals(connection)
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        print(f"Loading failed and the store was left as it was: {type(error).__name__}: {error}", file=sys.stderr)
        print("If the staged files were embedded with another model, rebuild them with: python -m planner.ingest.run --source all", file=sys.stderr)
        return 1
    finally:
        connection.close()
    if events + venues == 0:
        print("Loading finished but the store has no events or venues. Check data/staging.", file=sys.stderr)
        return 1
    print(f"Loaded {events} events ({first_date} to {last_date}) and {venues} visitable venues into {arguments.db}.")
    print("Start the app with: python -m planner.server")
    return 0


if __name__ == "__main__":
    sys.exit(main())
