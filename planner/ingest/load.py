import argparse
import csv
import json
import re
from datetime import datetime, time, timedelta
from pathlib import Path

import numpy as np

from planner import config, db
from planner.embeddings import vector_to_blob
from planner.ingest import curated
from planner.ingest.categories import map_category
from planner.ingest.districts import district_at, district_centroids, district_code
from planner.ingest.normalize import slugify
from planner.ingest.records import read_records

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
    "verified_at", "embedding",
]
HOURS_COLUMNS = ["venue_id", "weekday", "open_min", "close_min"]
DISCOUNT_COLUMNS = [
    "venue_id", "program", "label", "requires_flag", "price_type", "value", "weekdays", "start_min", "end_min",
    "valid_from", "valid_to", "needs_advance_step", "advance_step", "source_url", "verified_at", "notes",
]
TRAVEL_COLUMNS = [
    "origin_id", "dest_id", "period", "walk_min", "transit_min", "transit_fare_cents", "source", "computed_at",
]
EVENT_COLUMNS = [
    "source", "source_event_id", "title", "summary", "category", "tags", "location_text", "lat", "lon",
    "neighborhood_id", "date", "start_min", "end_min", "end_estimated", "drop_in", "visit_min",
    "list_price_cents", "price_max_cents", "price_note", "min_age", "image_url", "source_url", "fetched_at",
    "dedupe_key", "embedding",
]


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


def minimum_age(category):
    if category == "nightlife":
        return NIGHTLIFE_MIN_AGE
    return None


def event_row(record, vector, neighborhood_by_district):
    neighborhood_id = locate(record, neighborhood_by_district)
    plan_date, start_min, end_min, end_estimated = event_times(record)
    category = map_category(record)
    span_min = end_min - start_min
    drop_in = 0
    visit_min = None
    if span_min > DROP_IN_SPAN_MIN:
        drop_in = 1
        visit_min = DROP_IN_VISIT_MIN
    title = truncate(record.title, TITLE_LIMIT)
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
        "drop_in": drop_in,
        "visit_min": visit_min,
        "list_price_cents": None,
        "price_max_cents": None,
        "price_note": None,
        "min_age": minimum_age(category),
        "image_url": record.image_url,
        "source_url": record.source_url,
        "fetched_at": record.fetched_at,
        "dedupe_key": dedupe_key(title, plan_date, start_min, neighborhood_id),
        "embedding": vector_to_blob(vector),
    }


def venue_row(record, vector, neighborhood_by_district):
    neighborhood_id = locate(record, neighborhood_by_district)
    category = map_category(record)
    row = {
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
    }
    if record.source == curated.SOURCE:
        # Only a curated row, with admission and hours checked by a person, can be planned as a visit.
        details = record.details
        row["visitable"] = 1
        row["visit_min"] = details["visit_min"]
        row["admission_cents"] = details["admission_cents"]
        row["verified_at"] = details["verified_at"]
        if details["min_age"] is not None:
            row["min_age"] = details["min_age"]
    return row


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


def curated_venue_ids(connection):
    venue_ids = {}
    for row in connection.execute("SELECT id, source_id FROM venues WHERE source = ?", (curated.SOURCE,)):
        venue_ids[row["source_id"]] = row["id"]
    return venue_ids


def check_curated_staging(staging_dir, curated_dir, stats_by_source):
    """Return True when the curated venues are staged and match venues.csv."""
    if not (curated_dir / curated.VENUES_FILE).exists():
        return False
    venues = curated.read_venues(curated_dir)
    if curated.SOURCE not in stats_by_source:
        print(
            "warning: data/curated/venues.csv is not staged, so curated venues, hours, and discount rules "
            "are not loaded. Run: python -m planner.ingest.run --source curated"
        )
        return False
    staged_records = read_records(staging_dir / curated.SOURCE / "records.jsonl")
    curated.check_staging_is_current(venues, staged_records)
    return True


def load_curated_extras(connection, curated_dir, stats):
    venue_ids = curated_venue_ids(connection)
    hours = curated.read_hours(curated_dir, venue_ids)
    rules = curated.read_discounts(curated_dir, venue_ids)
    replace_all(connection, "venue_hours", HOURS_COLUMNS, hours)
    replace_all(connection, "discount_rules", DISCOUNT_COLUMNS, rules)
    stats["hours_loaded"] = len(hours)
    stats["discount_rules_loaded"] = len(rules)


def load_travel_times(connection, curated_dir, neighborhoods):
    neighborhood_ids = set()
    for row in neighborhoods:
        neighborhood_ids.add(row["id"])
    rows = curated.read_travel_times(curated_dir, neighborhood_ids)
    if rows:
        replace_all(connection, "travel_times", TRAVEL_COLUMNS, rows)
    return len(rows)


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
    curated_staged = check_curated_staging(staging_dir, curated_dir, stats_by_source)
    try:
        with connection:
            upsert_all(connection, "neighborhoods", NEIGHBORHOOD_COLUMNS, neighborhoods)
            replace_all(connection, "place_aliases", ALIAS_COLUMNS, aliases)
            # Hours and rules point at venues, so they go first and are rebuilt after the venues sync.
            connection.execute("DELETE FROM discount_rules")
            connection.execute("DELETE FROM venue_hours")
            for source, stats in stats_by_source.items():
                venue_rows = venue_rows_by_source.get(source, [])
                event_rows = event_rows_by_source.get(source, [])
                sync_source(connection, "venues", "source_id", VENUE_COLUMNS, source, venue_rows, stats)
                sync_source(connection, "events", "source_event_id", EVENT_COLUMNS, source, event_rows, stats)
            if curated_staged:
                load_curated_extras(connection, curated_dir, stats_by_source[curated.SOURCE])
            travel_count = load_travel_times(connection, curated_dir, neighborhoods)
            for stats in stats_by_source.values():
                stats["travel_times_loaded"] = travel_count
                record_run(connection, stats, started_at)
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
    text = (
        f"{stats['source']}: {stats['staged']} staged, {stats['inserted']} inserted, "
        f"{stats['updated']} updated, {stats['deleted']} deleted, skipped: {skipped}"
    )
    if "hours_loaded" in stats:
        text = text + f", {stats['hours_loaded']} opening-hours rows, {stats['discount_rules_loaded']} discount rules"
    return text


def parse_arguments():
    parser = argparse.ArgumentParser(description="Load the staged records and curated files into the SQLite store.")
    parser.add_argument("--db", type=Path, default=config.DATABASE_PATH, help="Path to the store")
    return parser.parse_args()


def main():
    arguments = parse_arguments()
    connection = db.connect(arguments.db)
    all_stats = load_store(connection)
    for stats in all_stats:
        print(describe(stats))
    if all_stats:
        print(f"travel_times: {all_stats[0]['travel_times_loaded']} rows")
    connection.close()


if __name__ == "__main__":
    main()
