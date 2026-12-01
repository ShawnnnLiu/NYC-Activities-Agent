import csv
import shutil

import pytest

from planner import config, db
from planner.ingest import load, travel_table

PAIRS = [
    ("mn-05", "bk-02"), ("mn-05", "mn-08"), ("mn-01", "mn-07"), ("bk-01", "mn-03"), ("bk-55", "mn-05"),
    ("mn-02", "mn-11"), ("bk-06", "mn-04"), ("mn-12", "mn-05"), ("bk-02", "bk-55"), ("mn-06", "mn-01"),
]


def make_dir(tmp_path, line):
    curated_dir = tmp_path / "curated"
    curated_dir.mkdir()
    for name in ["neighborhoods.csv", "place_aliases.csv"]:
        shutil.copy(config.CURATED_DIR / name, curated_dir / name)
    neighborhoods = {row["id"]: row for row in load.neighborhood_rows(curated_dir)}
    with open(curated_dir / travel_table.CHECKS_FILE, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(travel_table.CHECK_FIELDS)
        for origin_id, dest_id in PAIRS:
            minutes = travel_table.transit_minutes(neighborhoods[origin_id], neighborhoods[dest_id], line, "day")
            writer.writerow([origin_id, dest_id, minutes, "synthetic test route", "2026-11-30"])
    return curated_dir


def test_the_fit_recovers_the_line_and_writes_every_pair(tmp_path):
    curated_dir = make_dir(tmp_path, (20.0, 0.7))
    report = travel_table.build_table(curated_dir)
    assert report["intercept"] == pytest.approx(20.0, abs=1.5)
    assert report["slope"] == pytest.approx(0.7, abs=0.05)
    assert report["max_abs_error_min"] <= 1
    assert report["rows"] == 33 * 32 * 2
    rows = load.read_travel_times(curated_dir, {row["id"] for row in load.neighborhood_rows(curated_dir)})
    by_key = {(row["origin_id"], row["dest_id"], row["period"]): row for row in rows}
    assert by_key[("mn-05", "bk-02", "late")]["transit_min"] > by_key[("mn-05", "bk-02", "day")]["transit_min"]
    assert by_key[("mn-05", "bk-02", "day")]["transit_fare_cents"] == 300


def test_too_few_checks_are_refused(tmp_path):
    curated_dir = make_dir(tmp_path, (15.0, 1.0))
    lines = (curated_dir / travel_table.CHECKS_FILE).read_text().splitlines()
    (curated_dir / travel_table.CHECKS_FILE).write_text("\n".join(lines[:4]) + "\n")
    with pytest.raises(ValueError, match="at least 10"):
        travel_table.build_table(curated_dir)


def test_the_load_puts_the_built_table_into_the_store(tmp_path):
    curated_dir = make_dir(tmp_path, (18.0, 0.8))
    travel_table.build_table(curated_dir)
    staging = tmp_path / "staging"
    staging.mkdir()
    connection = db.connect(tmp_path / "store.db")
    load.load_store(connection, staging, curated_dir)
    count = connection.execute("SELECT COUNT(*) FROM travel_times").fetchone()[0]
    assert count == 33 * 32 * 2
    source = connection.execute("SELECT DISTINCT source FROM travel_times").fetchall()
    assert [row[0] for row in source] == [travel_table.SOURCE]
    connection.close()
