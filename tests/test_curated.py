import csv
import shutil

import numpy as np
import pytest

from planner import config, db
from planner.ingest import curated, load
from planner.ingest.records import write_records
from planner.memory.knowledge import visitable_venues_open_on

VENUE = {
    "source_id": "test-museum",
    "name": "Test Museum",
    "category": "museum",
    "summary": "A small museum near Times Square.",
    "address": "1 Test Street, New York, NY",
    "lat": "40.7580",
    "lon": "-73.9855",
    "admission_cents": "2500",
    "visit_min": "90",
    "min_age": "",
    "url": "https://example.org/museum",
    "source_url": "https://example.org/museum/visit",
    "verified_at": "2026-11-30",
}
HOURS = {
    "venue_source_id": "test-museum",
    "weekday": "4",
    "open": "10:00",
    "close": "17:30",
    "source_url": "https://example.org/museum/visit",
    "verified_at": "2026-11-30",
}
RULE = {
    "venue_source_id": "test-museum",
    "program": "student",
    "label": "Students with a valid ID",
    "requires_flag": "student",
    "price_type": "fixed",
    "value": "1500",
    "weekdays": "",
    "start": "",
    "end": "",
    "valid_from": "",
    "valid_to": "",
    "needs_advance_step": "0",
    "advance_step": "",
    "source_url": "https://example.org/museum/visit",
    "verified_at": "2026-11-30",
    "notes": "",
}


def write_csv(path, fields, rows):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def make_curated_dir(tmp_path, venues=(VENUE,), hours=(HOURS,), rules=(RULE,)):
    curated_dir = tmp_path / "curated"
    curated_dir.mkdir()
    for name in ["neighborhoods.csv", "place_aliases.csv"]:
        shutil.copy(config.CURATED_DIR / name, curated_dir / name)
    write_csv(curated_dir / curated.VENUES_FILE, curated.VENUE_FIELDS, venues)
    write_csv(curated_dir / curated.HOURS_FILE, curated.HOURS_FIELDS, hours)
    write_csv(curated_dir / curated.DISCOUNTS_FILE, curated.DISCOUNT_FIELDS, rules)
    return curated_dir


def stage_curated(tmp_path, curated_dir):
    """Stage venues.csv the way planner.ingest.run does, with fake vectors instead of an API call."""
    records = curated.extract(curated.read_venues(curated_dir), "2026-11-30T12:00:00-05:00")
    directory = tmp_path / "staging" / curated.SOURCE
    directory.mkdir(parents=True)
    write_records(records, directory / "records.jsonl")
    vectors = np.zeros((len(records), config.EMBED_DIMENSIONS), dtype=np.float32)
    vectors[:, 0] = 1.0
    np.save(directory / "embeddings.npy", vectors)
    manifest = (
        '{"source": "curated", "snapshot": null, "embedding_model": "' + config.MODEL_EMBED
        + '", "embedding_dimensions": ' + str(config.EMBED_DIMENSIONS) + "}"
    )
    (directory / "manifest.json").write_text(manifest, encoding="utf-8")
    return tmp_path / "staging"


def test_a_staged_curated_venue_loads_as_visitable_with_hours_and_rules(tmp_path):
    curated_dir = make_curated_dir(tmp_path)
    staging_dir = stage_curated(tmp_path, curated_dir)
    connection = db.connect(tmp_path / "planner.db")
    stats = load.load_store(connection, staging_dir=staging_dir, curated_dir=curated_dir)
    assert stats[0]["hours_loaded"] == 1
    assert stats[0]["discount_rules_loaded"] == 1
    venue = connection.execute("SELECT * FROM venues WHERE source = 'curated'").fetchone()
    assert venue["visitable"] == 1
    assert venue["visit_min"] == 90
    assert venue["admission_cents"] == 2500
    assert venue["neighborhood_id"] == "mn-05"
    open_on_friday = visitable_venues_open_on(connection, 4)
    assert [row["name"] for row in open_on_friday] == ["Test Museum"]
    assert open_on_friday[0]["open_min"] == 600
    assert open_on_friday[0]["close_min"] == 1050
    assert visitable_venues_open_on(connection, 0) == []
    rule = connection.execute("SELECT * FROM discount_rules").fetchone()
    assert rule["venue_id"] == venue["id"]
    assert rule["value"] == 1500
    assert rule["requires_flag"] == "student"


def test_loading_twice_keeps_the_same_rows(tmp_path):
    curated_dir = make_curated_dir(tmp_path)
    staging_dir = stage_curated(tmp_path, curated_dir)
    connection = db.connect(tmp_path / "planner.db")
    load.load_store(connection, staging_dir=staging_dir, curated_dir=curated_dir)
    load.load_store(connection, staging_dir=staging_dir, curated_dir=curated_dir)
    assert connection.execute("SELECT COUNT(*) FROM venue_hours").fetchone()[0] == 1
    assert connection.execute("SELECT COUNT(*) FROM discount_rules").fetchone()[0] == 1


def test_a_changed_venues_file_must_be_staged_again(tmp_path):
    curated_dir = make_curated_dir(tmp_path)
    staging_dir = stage_curated(tmp_path, curated_dir)
    changed = dict(VENUE, admission_cents="3000")
    write_csv(curated_dir / curated.VENUES_FILE, curated.VENUE_FIELDS, [changed])
    connection = db.connect(tmp_path / "planner.db")
    with pytest.raises(curated.CuratedError, match="--source curated"):
        load.load_store(connection, staging_dir=staging_dir, curated_dir=curated_dir)


def test_unstaged_curated_venues_are_skipped_with_a_warning(tmp_path, capsys):
    curated_dir = make_curated_dir(tmp_path)
    (tmp_path / "staging").mkdir()
    connection = db.connect(tmp_path / "planner.db")
    load.load_store(connection, staging_dir=tmp_path / "staging", curated_dir=curated_dir)
    assert "not staged" in capsys.readouterr().out
    assert connection.execute("SELECT COUNT(*) FROM venue_hours").fetchone()[0] == 0


@pytest.mark.parametrize("field, value, message", [
    ("category", "zoo", "unknown category"),
    ("visit_min", "", "visit_min"),
    ("lat", "", "lat and lon"),
    ("verified_at", "", "verified_at"),
])
def test_bad_venue_rows_are_rejected(tmp_path, field, value, message):
    curated_dir = make_curated_dir(tmp_path, venues=[dict(VENUE, **{field: value})])
    with pytest.raises(curated.CuratedError, match=message):
        curated.read_venues(curated_dir)


@pytest.mark.parametrize("changes, message", [
    ({"price_type": "free", "value": "100"}, "no value"),
    ({"price_type": "percent_off", "value": "150"}, "1 to 100"),
    ({"requires_flag": "veteran"}, "unknown flag"),
    ({"needs_advance_step": "1", "advance_step": ""}, "advance step"),
    ({"start": "17:00", "end": ""}, "both start and end"),
    ({"weekdays": "fri"}, "digits 0 to 6"),
    ({"venue_source_id": "nowhere"}, "unknown venue"),
])
def test_bad_discount_rows_are_rejected(tmp_path, changes, message):
    curated_dir = make_curated_dir(tmp_path, rules=[dict(RULE, **changes)])
    with pytest.raises(curated.CuratedError, match=message):
        curated.read_discounts(curated_dir, {"test-museum": 1})


def test_hours_can_end_after_midnight(tmp_path):
    late = dict(HOURS, close="25:00")
    curated_dir = make_curated_dir(tmp_path, hours=[late])
    assert curated.read_hours(curated_dir, {"test-museum": 1})[0]["close_min"] == 1500


def test_hours_that_close_before_they_open_are_rejected(tmp_path):
    backwards = dict(HOURS, open="18:00", close="10:00")
    curated_dir = make_curated_dir(tmp_path, hours=[backwards])
    with pytest.raises(curated.CuratedError, match="close must be after open"):
        curated.read_hours(curated_dir, {"test-museum": 1})


def test_the_committed_curated_files_are_valid():
    venues = curated.read_venues()
    venue_ids = {}
    for index, venue in enumerate(venues):
        venue_ids[venue["source_id"]] = index
    curated.read_hours(config.CURATED_DIR, venue_ids)
    curated.read_discounts(config.CURATED_DIR, venue_ids)
    neighborhood_ids = set()
    for row in load.neighborhood_rows(config.CURATED_DIR):
        neighborhood_ids.add(row["id"])
    curated.read_travel_times(config.CURATED_DIR, neighborhood_ids)
