from planner.tools.get_travel import (
    BASE_FARE_CENTS,
    SAME_NEIGHBORHOOD_WALK_MIN,
    Travel,
    period_for,
)

NEIGHBORHOODS = {
    "mn-02": {"lat": 40.7303, "lon": -74.0021},
    "mn-03": {"lat": 40.7260, "lon": -73.9990},
    "mn-12": {"lat": 40.8551, "lon": -73.9315},
}


class EmptyTable:
    def execute(self, query):
        return []


class OneRowTable:
    def execute(self, query):
        return [{"origin_id": "mn-02", "dest_id": "mn-12", "period": "day", "walk_min": None, "transit_min": 41, "transit_fare_cents": 300}]


def test_the_late_period_runs_from_eleven_at_night_to_five_in_the_morning():
    assert period_for(22 * 60 + 59) == "day"
    assert period_for(23 * 60) == "late"
    assert period_for(1440 + 4 * 60 + 59) == "late"
    assert period_for(1440 + 5 * 60) == "day"


def test_a_trip_inside_one_neighborhood_is_a_short_free_walk_marked_as_an_estimate():
    trip = Travel(EmptyTable(), NEIGHBORHOODS).trip("mn-02", "mn-02", 600)
    assert trip == {"mode": "walk", "minutes": SAME_NEIGHBORHOOD_WALK_MIN, "fare_cents": 0, "period": "day", "estimated": True}


def test_nearby_neighborhoods_walk_and_distant_ones_take_estimated_transit():
    travel = Travel(EmptyTable(), NEIGHBORHOODS)
    near = travel.trip("mn-02", "mn-03", 600)
    assert near["mode"] == "walk"
    assert near["estimated"] is True
    far = travel.trip("mn-02", "mn-12", 600)
    assert far["mode"] == "transit"
    assert far["fare_cents"] == BASE_FARE_CENTS
    late = travel.trip("mn-02", "mn-12", 1400)
    assert late["minutes"] > far["minutes"]


class CalibratedRowTable:
    def execute(self, query):
        return [{"origin_id": "mn-02", "dest_id": "mn-12", "period": "day", "walk_min": None, "transit_min": 41,
                 "transit_fare_cents": 300, "source": "calibrated_estimate"}]


def test_a_calibrated_table_row_is_still_marked_as_an_estimate():
    trip = Travel(CalibratedRowTable(), NEIGHBORHOODS).trip("mn-02", "mn-12", 600)
    assert trip["minutes"] == 41
    assert trip["estimated"] is True


def test_a_table_row_wins_over_the_estimate():
    trip = Travel(OneRowTable(), NEIGHBORHOODS).trip("mn-02", "mn-12", 600)
    assert trip == {"mode": "transit", "minutes": 41, "fare_cents": 300, "period": "day", "estimated": False}


def test_the_walking_limit_is_a_ceiling_and_a_long_walk_needs_a_reason():
    neighborhoods = {"mn-02": {"lat": 40.7303, "lon": -74.0021}, "mn-05": {"lat": 40.7523, "lon": -73.9841}}
    willing = Travel(EmptyTable(), neighborhoods, max_walk_min=60)
    assert willing.trip("mn-05", "mn-02", 600)["mode"] == "transit"
    saving = willing.with_walk_limit(60, walk_to_save_fares=True).trip("mn-05", "mn-02", 600)
    assert saving["mode"] == "walk"
    assert saving["minutes"] <= 60
    assert willing.with_walk_limit(30, walk_to_save_fares=True).trip("mn-05", "mn-02", 600)["mode"] == "transit"
