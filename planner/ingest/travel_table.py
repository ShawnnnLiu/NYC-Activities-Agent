"""Build data/curated/travel_times.csv from a distance estimate calibrated on hand-checked routes.

docs/06-data-pipeline.md section 6 recommends this method: start from the same distance estimate
that get_travel uses, check a sample of real routes by hand, scale the transit estimate to fit them,
and report the error on routes the fit did not see.

1. Fill data/curated/travel_checks.csv with at least MIN_CHECKS routes, read from a trip planner
   (Google Maps or the MTA trip planner), door to door, on a weekday around noon.
2. Run: python -m planner.ingest.travel_table
3. Load: python -m planner.ingest.load
"""

import argparse
import csv
import math
import statistics

from planner import config
from planner.ingest import load
from planner.tools.get_travel import (
    BASE_FARE_CENTS,
    GRID_DETOUR_FACTOR,
    LATE_NIGHT_EXTRA_WAIT_MIN,
    MAX_WALK_MIN,
    STATION_ACCESS_AND_WAIT_MIN,
    WALKING_KMH,
)
from planner.travel import AVERAGE_SUBWAY_KMH, haversine_km

CHECKS_FILE = "travel_checks.csv"
CHECK_FIELDS = ["origin_id", "dest_id", "checked_transit_min", "how_checked", "checked_at"]
MIN_CHECKS = 10
SOURCE = "calibrated_estimate"


def street_km(origin, destination):
    return haversine_km(origin["lat"], origin["lon"], destination["lat"], destination["lon"]) * GRID_DETOUR_FACTOR


def ride_minutes(origin, destination):
    """The part of the transit estimate that grows with distance."""
    return street_km(origin, destination) / AVERAGE_SUBWAY_KMH * 60


def read_checks(curated_dir, neighborhoods):
    path = curated_dir / CHECKS_FILE
    checks = []
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["origin_id"] not in neighborhoods or row["dest_id"] not in neighborhoods:
                raise ValueError(f"{CHECKS_FILE}: unknown neighborhood in {row}")
            if row["origin_id"] == row["dest_id"]:
                raise ValueError(f"{CHECKS_FILE}: a check needs two different neighborhoods, {row}")
            if not row["how_checked"] or not row["checked_at"]:
                raise ValueError(f"{CHECKS_FILE}: say how and when each route was checked, {row}")
            checks.append({**row, "checked_transit_min": int(row["checked_transit_min"])})
    return checks


def fit_scale(checks, neighborhoods):
    """The median ratio of checked ride time to estimated ride time. A median resists one odd route."""
    ratios = []
    for check in checks:
        ride = ride_minutes(neighborhoods[check["origin_id"]], neighborhoods[check["dest_id"]])
        checked_ride = check["checked_transit_min"] - STATION_ACCESS_AND_WAIT_MIN
        if ride > 0 and checked_ride > 0:
            ratios.append(checked_ride / ride)
    if not ratios:
        raise ValueError("no usable checks")
    return statistics.median(ratios)


def transit_minutes(origin, destination, scale, period):
    minutes = STATION_ACCESS_AND_WAIT_MIN + math.ceil(ride_minutes(origin, destination) * scale)
    if period == "late":
        minutes = minutes + LATE_NIGHT_EXTRA_WAIT_MIN
    return minutes


def leave_one_out_errors(checks, neighborhoods):
    """Absolute error of each check when the scale is fitted on all the other checks."""
    errors = []
    for index, check in enumerate(checks):
        others = checks[:index] + checks[index + 1:]
        scale = fit_scale(others, neighborhoods)
        estimate = transit_minutes(neighborhoods[check["origin_id"]], neighborhoods[check["dest_id"]], scale, "day")
        errors.append(abs(estimate - check["checked_transit_min"]))
    return errors


def build_rows(neighborhoods, scale, computed_at):
    rows = []
    for origin_id, origin in sorted(neighborhoods.items()):
        for dest_id, destination in sorted(neighborhoods.items()):
            if origin_id == dest_id:
                continue
            walk_min = math.ceil(street_km(origin, destination) / WALKING_KMH * 60)
            for period in ["day", "late"]:
                rows.append({
                    "origin_id": origin_id,
                    "dest_id": dest_id,
                    "period": period,
                    "walk_min": walk_min if walk_min <= MAX_WALK_MIN else "",
                    "transit_min": transit_minutes(origin, destination, scale, period),
                    "transit_fare_cents": BASE_FARE_CENTS,
                    "source": SOURCE,
                    "computed_at": computed_at,
                })
    return rows


def write_rows(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["origin_id", "dest_id", "period", "walk_min", "transit_min",
                                                    "transit_fare_cents", "source", "computed_at"])
        writer.writeheader()
        writer.writerows(rows)


def build_table(curated_dir=None):
    if curated_dir is None:
        curated_dir = config.CURATED_DIR
    neighborhoods = {}
    for row in load.neighborhood_rows(curated_dir):
        neighborhoods[row["id"]] = row
    checks = read_checks(curated_dir, neighborhoods)
    if len(checks) < MIN_CHECKS:
        raise ValueError(f"{CHECKS_FILE} has {len(checks)} checked routes; at least {MIN_CHECKS} are needed")
    scale = fit_scale(checks, neighborhoods)
    errors = leave_one_out_errors(checks, neighborhoods)
    rows = build_rows(neighborhoods, scale, config.now().date().isoformat())
    write_rows(curated_dir / load.curated.TRAVEL_FILE, rows)
    return {
        "checks": len(checks),
        "scale": scale,
        "mean_abs_error_min": statistics.mean(errors),
        "max_abs_error_min": max(errors),
        "rows": len(rows),
    }


def main():
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args()
    report = build_table()
    print(
        f"{report['checks']} checked routes, scale {report['scale']:.2f}, held-out error "
        f"mean {report['mean_abs_error_min']:.1f} min, max {report['max_abs_error_min']} min; "
        f"wrote {report['rows']} rows"
    )


if __name__ == "__main__":
    main()
