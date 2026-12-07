import numpy as np
import pytest

from planner import db
from planner.config import EMBED_DIMENSIONS
from planner.embeddings import vector_to_blob
from planner.models import SearchEventsRequest
from planner.tools.search_events import search_events

SATURDAY = "2026-12-05"
JAZZ_AXIS = 0
HISTORY_AXIS = 1
FITNESS_AXIS = 2
INTEREST_AXES = {"jazz": JAZZ_AXIS, "history": HISTORY_AXIS, "fitness": FITNESS_AXIS}


def axis_vector(axis, weight=1.0):
    vector = np.zeros(EMBED_DIMENSIONS, dtype=np.float32)
    vector[axis] = weight
    vector[EMBED_DIMENSIONS - 1] = np.sqrt(1.0 - weight * weight)
    return vector


class FakeEmbedder:
    def __init__(self):
        self.calls = []

    def __call__(self, queries):
        self.calls.append(list(queries))
        rows = []
        for query in queries:
            rows.append(axis_vector(INTEREST_AXES[query]))
        return np.vstack(rows)


def failing_embedder(queries):
    raise RuntimeError("quota exhausted")


def add_neighborhood(connection, neighborhood_id, district, name, lat, lon):
    connection.execute(
        "INSERT INTO neighborhoods (id, district, name, borough, lat, lon, source_url, verified_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (neighborhood_id, district, name, "manhattan" if district < 200 else "brooklyn", lat, lon, "https://example.org", "2026-11-24"),
    )


def add_event(connection, title, vector, **overrides):
    row = {
        "source": "nyc_parks",
        "source_event_id": title,
        "title": title,
        "category": "music",
        "tags": "[]",
        "neighborhood_id": "mn-05",
        "date": SATURDAY,
        "start_min": 840,
        "end_min": 960,
        "drop_in": 0,
        "visit_min": None,
        "list_price_cents": None,
        "min_age": None,
        "source_url": "https://example.org/" + title,
        "fetched_at": "2026-11-24T01:00:00-05:00",
        "dedupe_key": title,
        "embedding": vector_to_blob(vector),
    }
    row.update(overrides)
    columns = list(row)
    values = []
    for column in columns:
        values.append(row[column])
    marks = ", ".join(["?"] * len(columns))
    cursor = connection.execute(f"INSERT INTO events ({', '.join(columns)}) VALUES ({marks})", values)
    return "evt:" + str(cursor.lastrowid)


def add_visitable_venue(connection, name, vector, open_min, close_min, visit_min, weekday=5):
    cursor = connection.execute(
        "INSERT INTO venues (source, source_id, name, neighborhood_id, category, visitable, visit_min, "
        "admission_cents, source_url, verified_at, embedding) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)",
        ("curated", name, name, "mn-05", "museum", visit_min, 3000, "https://example.org/" + name, "2026-11-20", vector_to_blob(vector)),
    )
    connection.execute(
        "INSERT INTO venue_hours (venue_id, weekday, open_min, close_min) VALUES (?, ?, ?, ?)",
        (cursor.lastrowid, weekday, open_min, close_min),
    )
    return "ven:" + str(cursor.lastrowid)


@pytest.fixture
def connection(tmp_path):
    connection = db.connect(tmp_path / "store.db")
    db.create_schema(connection)
    add_neighborhood(connection, "mn-05", 105, "Midtown", 40.7523, -73.9841)
    add_neighborhood(connection, "mn-07", 107, "Upper West Side", 40.7872, -73.9761)
    add_neighborhood(connection, "mn-12", 112, "Washington Heights and Inwood", 40.8551, -73.9315)
    add_neighborhood(connection, "bk-13", 313, "Coney Island and Brighton Beach", 40.5807, -73.9822)
    yield connection
    connection.close()


def request(**overrides):
    values = {
        "date": SATURDAY,
        "window": {"start_min": 600, "end_min": 1260},
        "start_neighborhood_id": "mn-05",
    }
    values.update(overrides)
    return SearchEventsRequest(**values)


def candidate_ids(result):
    ids = []
    for candidate in result.candidates:
        ids.append(candidate.candidate_id)
    return ids


def test_fixed_events_must_fit_the_window_and_drop_in_events_are_clipped(connection):
    inside = add_event(connection, "Inside", axis_vector(JAZZ_AXIS))
    too_early = add_event(connection, "Too early", axis_vector(JAZZ_AXIS), start_min=540, end_min=660)
    market = add_event(
        connection, "Market", axis_vector(JAZZ_AXIS), category="market_food",
        start_min=360, end_min=1080, drop_in=1, visit_min=60,
    )
    result = search_events(connection, request(), FakeEmbedder())
    assert set(candidate_ids(result)) == {inside, market}
    assert too_early not in candidate_ids(result)
    market_candidate = result.candidates[candidate_ids(result).index(market)]
    assert market_candidate.kind == "open"
    assert (market_candidate.available.start_min, market_candidate.available.end_min) == (600, 1080)
    assert market_candidate.duration_min == 60
    assert result.filter_counts["hours"] == 1


def test_venue_visit_needs_its_visit_length_inside_the_clipped_hours(connection):
    long_enough = add_visitable_venue(connection, "Long enough", axis_vector(HISTORY_AXIS), 540, 1020, 120)
    too_short = add_visitable_venue(connection, "Too short", axis_vector(HISTORY_AXIS), 540, 660, 90)
    closed_saturday = add_visitable_venue(connection, "Closed Saturday", axis_vector(HISTORY_AXIS), 540, 1020, 60, weekday=0)
    result = search_events(connection, request(), FakeEmbedder())
    assert candidate_ids(result) == [long_enough]
    assert too_short not in candidate_ids(result)
    assert closed_saturday not in candidate_ids(result)
    venue = result.candidates[0]
    assert (venue.available.start_min, venue.available.end_min) == (600, 1020)
    assert venue.as_of.isoformat() == "2026-11-20"


def test_area_filter_uses_the_travel_table_and_falls_back_to_the_distance_bound(connection):
    near = add_event(connection, "Near", axis_vector(JAZZ_AXIS), neighborhood_id="mn-07")
    far = add_event(connection, "Far", axis_vector(JAZZ_AXIS), neighborhood_id="bk-13")
    result = search_events(connection, request(start_neighborhood_id="mn-12"), FakeEmbedder())
    assert candidate_ids(result) == [near]
    assert result.filter_counts["area"] == 1
    connection.execute(
        "INSERT INTO travel_times (origin_id, dest_id, period, transit_min, transit_fare_cents, source, computed_at) "
        "VALUES ('mn-12', 'mn-07', 'day', 75, 300, 'test', '2026-11-24')"
    )
    result = search_events(connection, request(start_neighborhood_id="mn-12"), FakeEmbedder())
    assert candidate_ids(result) == []
    assert far not in candidate_ids(result)


def test_price_cap_keeps_unknown_prices(connection):
    cheap = add_event(connection, "Cheap", axis_vector(JAZZ_AXIS), list_price_cents=1500)
    pricey = add_event(connection, "Pricey", axis_vector(JAZZ_AXIS), list_price_cents=5000)
    unknown = add_event(connection, "Unknown", axis_vector(JAZZ_AXIS))
    result = search_events(connection, request(max_price_cents=2000), FakeEmbedder())
    assert set(candidate_ids(result)) == {cheap, unknown}
    assert pricey not in candidate_ids(result)
    assert result.filter_counts["price"] == 1


def test_age_and_nightlife_rules(connection):
    club = add_event(connection, "Club", axis_vector(JAZZ_AXIS), category="nightlife", min_age=21)
    ages_18 = add_event(connection, "Ages 18", axis_vector(JAZZ_AXIS), min_age=18)
    unknown_band = search_events(connection, request(include_nightlife=True), FakeEmbedder())
    assert candidate_ids(unknown_band) == []
    assert unknown_band.filter_counts["age"] == 2
    adult = search_events(connection, request(age_band="21_plus", include_nightlife=True), FakeEmbedder())
    assert set(candidate_ids(adult)) == {club, ages_18}
    no_nightlife = search_events(connection, request(age_band="21_plus"), FakeEmbedder())
    assert candidate_ids(no_nightlife) == [ages_18]
    assert no_nightlife.filter_counts["nightlife"] == 1
    young = search_events(connection, request(age_band="18_to_20", include_nightlife=True), FakeEmbedder())
    assert candidate_ids(young) == [ages_18]


def test_filter_counts_only_count_items_blocked_by_one_filter(connection):
    add_event(connection, "Early and pricey", axis_vector(JAZZ_AXIS), start_min=480, end_min=540, list_price_cents=9000)
    excluded = add_event(connection, "Excluded", axis_vector(JAZZ_AXIS))
    result = search_events(connection, request(max_price_cents=1000, exclude_ids=[excluded]), FakeEmbedder())
    assert result.candidates == []
    assert result.ranking == "none"
    assert result.filter_counts == {"sold_out": 0, "hours": 0, "area": 0, "price": 0, "age": 0, "nightlife": 0, "category": 0, "excluded": 1}


def test_an_avoided_kind_is_never_a_candidate_and_is_counted(connection):
    add_event(connection, "Jazz", axis_vector(JAZZ_AXIS))
    add_event(connection, "Spin class", axis_vector(JAZZ_AXIS), category="fitness")
    result = search_events(connection, request(exclude_categories=["fitness"]), FakeEmbedder())
    titles = []
    for candidate in result.candidates:
        titles.append(candidate.title)
    assert titles == ["Jazz"]
    assert result.filter_counts["category"] == 1


def test_each_item_is_scored_by_its_closest_interest(connection):
    jazz = add_event(connection, "Jazz", axis_vector(JAZZ_AXIS, 0.9))
    history = add_event(connection, "History", axis_vector(HISTORY_AXIS, 0.8), category="tour_talk")
    fitness = add_event(connection, "Fitness", axis_vector(FITNESS_AXIS, 0.95), category="fitness")
    result = search_events(connection, request(interests=["Jazz", "history"]), FakeEmbedder())
    assert result.ranking == "embedding"
    assert candidate_ids(result) == [jazz, history, fitness]
    closest = []
    for candidate in result.candidates:
        closest.append((candidate.closest_interest, candidate.score))
    assert closest == [("jazz", 0.9), ("history", 0.8), (None, 0.0)]


def test_limit_and_store_as_of(connection):
    add_event(connection, "Older", axis_vector(JAZZ_AXIS, 0.5), fetched_at="2026-11-20T01:00:00-05:00")
    newer = add_event(connection, "Newer", axis_vector(JAZZ_AXIS, 0.9))
    result = search_events(connection, request(interests=["jazz"], limit=1), FakeEmbedder())
    assert candidate_ids(result) == [newer]
    assert result.store_as_of.isoformat() == "2026-11-24"


def test_interest_vectors_are_cached_between_searches(connection):
    add_event(connection, "Jazz", axis_vector(JAZZ_AXIS))
    embedder = FakeEmbedder()
    search_events(connection, request(interests=["jazz", "history"]), embedder)
    search_events(connection, request(interests=["  JAZZ ", "history", "fitness"]), embedder)
    assert embedder.calls == [["jazz", "history"], ["fitness"]]


def test_embedding_failure_falls_back_to_keyword_share(connection):
    walk = add_event(connection, "Harlem history walk", axis_vector(JAZZ_AXIS), category="tour_talk", tags='["History"]')
    concert = add_event(connection, "Jazz concert", axis_vector(HISTORY_AXIS))
    result = search_events(connection, request(interests=["harlem history"]), failing_embedder)
    assert result.ranking == "keyword"
    assert candidate_ids(result) == [walk, concert]
    assert result.candidates[0].score == 1.0
    assert result.candidates[0].closest_interest == "harlem history"
    assert result.candidates[1].closest_interest is None


def test_no_interests_alternates_categories_cheapest_first(connection):
    music_free = add_event(connection, "Music free", axis_vector(JAZZ_AXIS), list_price_cents=0)
    music_paid = add_event(connection, "Music paid", axis_vector(JAZZ_AXIS), list_price_cents=2000)
    music_unknown = add_event(connection, "Music unknown", axis_vector(JAZZ_AXIS))
    talk = add_event(connection, "Talk", axis_vector(HISTORY_AXIS), category="tour_talk", list_price_cents=1000)
    embedder = FakeEmbedder()
    result = search_events(connection, request(), embedder)
    assert result.ranking == "category_round_robin"
    assert candidate_ids(result) == [music_free, talk, music_paid, music_unknown]
    assert embedder.calls == []


def test_candidates_carry_the_image_url(connection):
    pictured = add_event(connection, "Pictured", axis_vector(JAZZ_AXIS), image_url="https://example.org/p.jpg")
    plain = add_event(connection, "Plain", axis_vector(JAZZ_AXIS))
    images = {}
    for candidate in search_events(connection, request()).candidates:
        images[candidate.candidate_id] = candidate.image_url
    assert images == {pictured: "https://example.org/p.jpg", plain: None}


def test_unknown_start_neighborhood_is_rejected(connection):
    with pytest.raises(ValueError):
        search_events(connection, request(start_neighborhood_id="mn-99"), FakeEmbedder())
