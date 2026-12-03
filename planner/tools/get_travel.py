import math

from planner.travel import AVERAGE_SUBWAY_KMH, haversine_km

LATE_START_MIN = 23 * 60
LATE_END_MIN = 5 * 60
MINUTES_IN_DAY = 1440
MAX_WALK_MIN = 20
SAME_NEIGHBORHOOD_WALK_MIN = 10
GRID_DETOUR_FACTOR = 4 / math.pi
# Slow end of the typical preferred walking speed range, 1.10 to 1.65 m/s: https://en.wikipedia.org/wiki/Walking_pace
WALKING_KMH = 1.1 * 3.6
STATION_ACCESS_AND_WAIT_MIN = 10
LATE_NIGHT_EXTRA_WAIT_MIN = 10
# MTA base subway and bus fare of $3.00 since January 4, 2026: https://www.mta.info/press-release/mta-board-adopts-fare-and-toll-increases-take-effect-january-2026
BASE_FARE_CENTS = 300
CALIBRATED_SOURCE = "calibrated_estimate"


class Travel:
    def __init__(self, connection, neighborhoods, max_walk_min=MAX_WALK_MIN, table=None, walk_to_save_fares=False):
        self.connection = connection
        self.neighborhoods = neighborhoods
        # The longest leg walked instead of taking transit. The user can raise or lower it.
        self.max_walk_min = max_walk_min
        self.walk_to_save_fares = walk_to_save_fares
        self.table = self.load_table() if table is None else table

    def with_walk_limit(self, max_walk_min, walk_to_save_fares=False):
        if max_walk_min == self.max_walk_min and walk_to_save_fares == self.walk_to_save_fares:
            return self
        return Travel(self.connection, self.neighborhoods, max_walk_min, self.table, walk_to_save_fares)

    def load_table(self):
        rows = {}
        query = "SELECT origin_id, dest_id, period, walk_min, transit_min, transit_fare_cents, source FROM travel_times"
        for row in self.connection.execute(query):
            rows[(row["origin_id"], row["dest_id"], row["period"])] = dict(row)
        return rows

    def leg(self, from_id, to_id, from_neighborhood_id, to_neighborhood_id, depart_min):
        trip = self.trip(from_neighborhood_id, to_neighborhood_id, depart_min)
        return {"from_id": from_id, "to_id": to_id, "depart_min": depart_min, **trip}

    def trip(self, origin_id, dest_id, depart_min):
        period = period_for(depart_min)
        if origin_id == dest_id:
            return walk(SAME_NEIGHBORHOOD_WALK_MIN, period, True)
        row = self.table.get((origin_id, dest_id, period))
        if row is not None:
            return from_table_row(row, period, self.max_walk_min, self.walk_to_save_fares)
        return self.estimate(origin_id, dest_id, period)

    def estimate(self, origin_id, dest_id, period):
        origin = self.neighborhoods[origin_id]
        destination = self.neighborhoods[dest_id]
        street_km = haversine_km(origin["lat"], origin["lon"], destination["lat"], destination["lon"]) * GRID_DETOUR_FACTOR
        walk_min = math.ceil(street_km / WALKING_KMH * 60)
        transit_min = STATION_ACCESS_AND_WAIT_MIN + math.ceil(street_km / AVERAGE_SUBWAY_KMH * 60)
        if period == "late":
            transit_min = transit_min + LATE_NIGHT_EXTRA_WAIT_MIN
        if walks(walk_min, transit_min, self.max_walk_min, self.walk_to_save_fares):
            return walk(walk_min, period, True)
        return {"mode": "transit", "minutes": transit_min, "fare_cents": BASE_FARE_CENTS, "period": period, "estimated": True}


def period_for(depart_min):
    clock_min = depart_min % MINUTES_IN_DAY
    if clock_min >= LATE_START_MIN or clock_min < LATE_END_MIN:
        return "late"
    return "day"


def walk(minutes, period, estimated):
    return {"mode": "walk", "minutes": minutes, "fare_cents": 0, "period": period, "estimated": estimated}


def walks(walk_min, transit_min, max_walk_min, walk_to_save_fares):
    if walk_min is None or walk_min > max_walk_min:
        return False
    if walk_to_save_fares or walk_min <= MAX_WALK_MIN:
        return True
    return walk_min <= transit_min


def from_table_row(row, period, max_walk_min=MAX_WALK_MIN, walk_to_save_fares=False):
    # A row built by planner.ingest.travel_table is a calibrated estimate, not a measured trip, so it stays marked as one.
    estimated = row.get("source") == CALIBRATED_SOURCE
    if walks(row["walk_min"], row["transit_min"], max_walk_min, walk_to_save_fares):
        return walk(row["walk_min"], period, estimated)
    return {
        "mode": "transit",
        "minutes": row["transit_min"],
        "fare_cents": row["transit_fare_cents"],
        "period": period,
        "estimated": estimated,
    }
