import json
from datetime import date

import numpy as np
import pytest

from planner import config, db
from planner.ingest import load
from planner.ingest.categories import CATEGORIES_BY_SOURCE, map_category
from planner.ingest.records import StagedRecord, write_records
from planner.models import CATEGORIES

TIMES_SQUARE = (40.7580, -73.9855)
ASTORIA = (40.7643, -73.9235)


def make_record(source_id, source="nyc_parks", kind="event", lat=TIMES_SQUARE[0], lon=TIMES_SQUARE[1], **overrides):
    values = {
        "record_id": source + ":" + source_id,
        "source": source,
        "source_id": source_id,
        "kind": kind,
        "title": "Winter Tree ID",
        "description": "Learn to identify trees in winter.",
        "category_hint": "Nature",
        "tags": ["Nature", "Best for Kids"],
        "location_text": "Bryant Park",
        "lat": lat,
        "lon": lon,
        "borough": "manhattan",
        "area_hint": None,
        "start": "2026-12-05T13:00",
        "end": "2026-12-05T14:00",
        "url": None,
        "source_url": "https://example.org/" + source_id,
        "fetched_at": "2026-11-24T01:00:00-05:00",
        "details": {},
    }
    values.update(overrides)
    return StagedRecord(**values)


def neighborhood_by_district():
    rows = load.neighborhood_rows(config.CURATED_DIR)
    by_district = {}
    for row in rows:
        by_district[row["district"]] = row["id"]
    return by_district


def unit_vector(axis):
    vector = np.zeros(config.EMBED_DIMENSIONS, dtype=np.float32)
    vector[axis] = 1.0
    return vector


def write_staging(directory, source, records):
    directory.mkdir(parents=True, exist_ok=True)
    write_records(records, directory / "records.jsonl")
    vectors = []
    for index in range(len(records)):
        vectors.append(unit_vector(index))
    np.save(directory / "embeddings.npy", np.vstack(vectors).astype(np.float32))
    manifest = {
        "source": source,
        "snapshot": "data/snapshots/" + source + "/2026-11-24.json.gz",
        "embedding_model": config.MODEL_EMBED,
        "embedding_dimensions": config.EMBED_DIMENSIONS,
    }
    with open(directory / "manifest.json", "w", encoding="utf-8") as handle:
        json.dump(manifest, handle)


def test_truncate_cuts_at_a_word_boundary():
    assert load.truncate("short", 10) == "short"
    assert load.truncate("one two three four five six", 16) == "one two three..."
    assert len(load.truncate("x" * 400, 300)) == 300
    assert load.truncate(None, 10) is None


def test_events_before_five_in_the_morning_belong_to_the_previous_plan_date():
    assert load.plan_date_and_start("2026-12-05T01:30") == (date(2026, 12, 4), 1530)
    assert load.plan_date_and_start("2026-12-05T05:00") == (date(2026, 12, 5), 300)
    record = make_record("1", start="2026-12-05T22:00", end="2026-12-06T02:00")
    assert load.event_times(record) == (date(2026, 12, 5), 1320, 1560, 0)


def test_missing_end_uses_the_default_length_and_bad_times_are_skipped():
    _plan_date, start_min, end_min, end_estimated = load.event_times(make_record("1", end=None))
    assert (end_min - start_min, end_estimated) == (load.DEFAULT_EVENT_MIN, 1)
    with pytest.raises(load.Skip, match="end_before_start"):
        load.event_times(make_record("2", end="2026-12-05T12:00"))
    with pytest.raises(load.Skip, match="no_start_time"):
        load.event_times(make_record("3", start=None))


def test_records_are_placed_by_coordinates_then_by_community_board():
    districts = neighborhood_by_district()
    assert load.locate(make_record("1"), districts) == "mn-05"
    by_board = make_record("2", lat=None, lon=None, details={"community_board": "10, 11,"})
    assert load.locate(by_board, districts) == "mn-10"
    brooklyn_park = make_record("3", lat=None, lon=None, borough="brooklyn", details={"community_board": "2, 55, 8,"})
    assert load.locate(brooklyn_park, districts) == "bk-02"
    with pytest.raises(load.Skip, match="outside_area"):
        load.locate(make_record("4", lat=ASTORIA[0], lon=ASTORIA[1]), districts)
    with pytest.raises(load.Skip, match="unplaced"):
        load.locate(make_record("5", lat=None, lon=None), districts)


def test_long_events_become_drop_in_visits():
    districts = neighborhood_by_district()
    market = make_record("1", start="2026-12-05T08:00", end="2026-12-05T17:00")
    row = load.event_row(market, unit_vector(0), districts)
    assert (row["drop_in"], row["visit_min"]) == (1, load.DROP_IN_VISIT_MIN)
    class_row = load.event_row(make_record("2"), unit_vector(0), districts)
    assert (class_row["drop_in"], class_row["visit_min"]) == (0, None)
    assert class_row["category"] == "outdoors"
    assert class_row["date"] == "2026-12-05"
    assert class_row["dedupe_key"] == "winter-tree-id|2026-12-05|13|mn-05"


def test_an_image_from_a_merged_duplicate_fills_the_kept_row():
    districts = neighborhood_by_district()
    parks = load.event_row(make_record("1"), unit_vector(0), districts)
    permitted_record = make_record("2", source="nyc_permitted_events", category_hint="Parade", image_url="https://example.org/a.jpg")
    permitted = load.event_row(permitted_record, unit_vector(1), districts)
    kept, _merged_away = load.merge_duplicates([permitted, parks])
    assert kept[0]["source"] == "nyc_parks"
    assert kept[0]["image_url"] == "https://example.org/a.jpg"


def test_an_older_store_gains_the_image_columns(tmp_path):
    old_schema_lines = []
    for line in db.SCHEMA_PATH.read_text(encoding="utf-8").splitlines():
        if "image_url" not in line:
            old_schema_lines.append(line)
    connection = db.connect(tmp_path / "old.db")
    connection.executescript("\n".join(old_schema_lines))
    assert "image_url" not in db.column_names(connection, "events")
    db.create_schema(connection)
    for table in ("venues", "events"):
        assert "image_url" in db.column_names(connection, table)
    db.create_schema(connection)
    connection.close()


def test_duplicates_keep_the_higher_priority_source_and_fill_its_gaps():
    districts = neighborhood_by_district()
    parks = load.event_row(make_record("1", description=""), unit_vector(0), districts)
    permitted = load.event_row(make_record("2", source="nyc_permitted_events", category_hint="Parade"), unit_vector(1), districts)
    kept, merged_away = load.merge_duplicates([permitted, parks])
    assert len(kept) == 1
    assert kept[0]["source"] == "nyc_parks"
    assert kept[0]["summary"] == "Learn to identify trees in winter."
    assert merged_away[0]["source"] == "nyc_permitted_events"


def test_every_mapped_category_is_in_the_fixed_list():
    for table in CATEGORIES_BY_SOURCE.values():
        for category in table.values():
            assert category in CATEGORIES


def test_category_comes_from_the_first_label_the_table_knows():
    assert map_category(make_record("1", category_hint="Recreation Center Programming", tags=["Seniors", "Art"])) == "art"
    assert map_category(make_record("2", category_hint="", tags=[])) == "other"
    nightclub = make_record("3", source="wikivoyage", kind="venue", category_hint="Nightclubs", tags=[])
    assert map_category(nightclub) == "nightlife"


def test_load_store_upserts_by_source_id_and_deletes_what_left_staging(tmp_path):
    staging_dir = tmp_path / "staging"
    parks = [
        make_record("1"),
        make_record("2", title="Owl Prowl"),
        make_record("3", title="Far away", lat=ASTORIA[0], lon=ASTORIA[1]),
    ]
    write_staging(staging_dir / "nyc_parks", "nyc_parks", parks)
    venues = [make_record("Q1", source="wikivoyage", kind="venue", category_hint="Nightclubs", start=None, end=None)]
    write_staging(staging_dir / "wikivoyage", "wikivoyage", venues)
    connection = db.connect(tmp_path / "store.db")

    first = load.load_store(connection, staging_dir, config.CURATED_DIR)
    parks_stats = first[0]
    assert (parks_stats["inserted"], parks_stats["skipped_reasons"]) == (2, {"outside_area": 1})
    first_ids = {}
    for row in connection.execute("SELECT id, source_event_id FROM events"):
        first_ids[row["source_event_id"]] = row["id"]
    venue = connection.execute("SELECT category, min_age, visitable FROM venues").fetchone()
    assert (venue["category"], venue["min_age"], venue["visitable"]) == ("nightlife", 21, 0)

    second = load.load_store(connection, staging_dir, config.CURATED_DIR)
    assert (second[0]["inserted"], second[0]["updated"], second[0]["deleted"]) == (0, 0, 0)

    write_staging(staging_dir / "nyc_parks", "nyc_parks", [make_record("1", title="Winter Tree ID (renamed)")])
    third = load.load_store(connection, staging_dir, config.CURATED_DIR)
    assert (third[0]["inserted"], third[0]["updated"], third[0]["deleted"]) == (0, 1, 1)
    remaining = connection.execute("SELECT id, title FROM events WHERE source = 'nyc_parks'").fetchall()
    assert len(remaining) == 1
    assert remaining[0]["id"] == first_ids["1"]
    assert remaining[0]["title"] == "Winter Tree ID (renamed)"

    runs = connection.execute("SELECT COUNT(*) AS count FROM ingest_runs").fetchone()
    # Each load records the parks, Wikivoyage, curated venues, and curated events.
    assert runs["count"] == 12
    neighborhoods = connection.execute("SELECT COUNT(*) AS count FROM neighborhoods").fetchone()
    assert neighborhoods["count"] == 33
    connection.close()


def test_curated_rows_need_a_source_and_a_verified_date(tmp_path):
    curated_dir = tmp_path / "curated"
    curated_dir.mkdir()
    (curated_dir / "neighborhoods.csv").write_text(
        "id,district,name,borough,source_url,verified_at\nmn-05,105,Midtown,manhattan,https://example.org,\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="source_url and verified_at"):
        load.neighborhood_rows(curated_dir)
