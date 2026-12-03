"""Build data/curated/travel_times.csv from a distance estimate calibrated on hand-checked routes.

docs/06-data-pipeline.md section 6 recommends this method: start from the same distance estimate
that get_travel uses, check a sample of real routes by hand, fit the transit estimate to them,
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
    CALIBRATED_SOURCE,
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
SOURCE = CALIBRATED_SOURCE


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


def fit_line(checks, neighborhoods):
    """Least-squares fit of checked minutes = intercept + slope * estimated ride minutes.

    A plain scale on the ride time was tried first and did worse than no calibration: short trips take longer than
    their distance suggests (the walk to and from stations), and long trips are faster (express trains). An intercept
    absorbs the first and a slope below 1 the second.
    """
    rides = []
    minutes = []
    for check in checks:
        rides.append(ride_minutes(neighborhoods[check["origin_id"]], neighborhoods[check["dest_id"]]))
        minutes.append(check["checked_transit_min"])
    if len(rides) < 2 or len(set(rides)) < 2:
        raise ValueError("the fit needs at least two routes of different lengths")
    mean_ride = statistics.mean(rides)
    mean_minutes = statistics.mean(minutes)
    spread = 0.0
    covariance = 0.0
    for ride, checked in zip(rides, minutes, strict=True):
        spread = spread + (ride - mean_ride) ** 2
        covariance = covariance + (ride - mean_ride) * (checked - mean_minutes)
    slope = covariance / spread
    return mean_minutes - slope * mean_ride, slope


def transit_minutes(origin, destination, line, period):
    intercept, slope = line
    minutes = max(1, round(intercept + slope * ride_minutes(origin, destination)))
    if period == "late":
        minutes = minutes + LATE_NIGHT_EXTRA_WAIT_MIN
    return minutes


def leave_one_out_errors(checks, neighborhoods):
    """Absolute error of each check when the line is fitted on all the other checks."""
    errors = []
    for index, check in enumerate(checks):
        others = checks[:index] + checks[index + 1:]
        line = fit_line(others, neighborhoods)
        estimate = transit_minutes(neighborhoods[check["origin_id"]], neighborhoods[check["dest_id"]], line, "day")
        errors.append(abs(estimate - check["checked_transit_min"]))
    return errors


def uncalibrated_errors(checks, neighborhoods):
    """Absolute error of get_travel's own estimate, for comparison."""
    errors = []
    for check in checks:
        ride = ride_minutes(neighborhoods[check["origin_id"]], neighborhoods[check["dest_id"]])
        estimate = STATION_ACCESS_AND_WAIT_MIN + math.ceil(ride)
        errors.append(abs(estimate - check["checked_transit_min"]))
    return errors


def build_rows(neighborhoods, line, computed_at):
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
                    "transit_min": transit_minutes(origin, destination, line, period),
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
    line = fit_line(checks, neighborhoods)
    errors = leave_one_out_errors(checks, neighborhoods)
    baseline = uncalibrated_errors(checks, neighborhoods)
    rows = build_rows(neighborhoods, line, config.now().date().isoformat())
    write_rows(curated_dir / load.TRAVEL_FILE, rows)
    return {
        "checks": len(checks),
        "intercept": line[0],
        "slope": line[1],
        "mean_abs_error_min": statistics.mean(errors),
        "max_abs_error_min": max(errors),
        "uncalibrated_mean_abs_error_min": statistics.mean(baseline),
        "uncalibrated_max_abs_error_min": max(baseline),
        "rows": len(rows),
    }


def main():
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args()
    report = build_table()
    print(
        f"{report['checks']} checked routes, minutes = {report['intercept']:.1f} + {report['slope']:.2f} x ride; "
        f"held-out error mean {report['mean_abs_error_min']:.1f} min, max {report['max_abs_error_min']} min "
        f"(uncalibrated: mean {report['uncalibrated_mean_abs_error_min']:.1f}, max {report['uncalibrated_max_abs_error_min']}); "
        f"wrote {report['rows']} rows"
    )


if __name__ == "__main__":
    main()
