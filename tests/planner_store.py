import numpy as np

from planner import db
from planner.config import EMBED_DIMENSIONS
from planner.embeddings import vector_to_blob
from planner.llm import ModelCallFailed

SATURDAY = "2026-12-05"
SUNDAY = "2026-12-06"
TODAY = "2026-12-01"

NEIGHBORHOODS = [
    ("mn-02", 102, "Greenwich Village and SoHo", 40.7303, -74.0021),
    ("mn-04", 104, "Chelsea and Hell's Kitchen", 40.7579, -73.9990),
    ("mn-05", 105, "Midtown", 40.7523, -73.9841),
    ("mn-07", 107, "Upper West Side", 40.7872, -73.9761),
]
ALIASES = [("times square", "mn-05"), ("midtown", "mn-05"), ("chelsea", "mn-04"), ("upper west side", "mn-07")]


def unit_vector():
    vector = np.zeros(EMBED_DIMENSIONS, dtype=np.float32)
    vector[0] = 1.0
    return vector


def add_neighborhoods(connection):
    for neighborhood_id, district, name, lat, lon in NEIGHBORHOODS:
        connection.execute(
            "INSERT INTO neighborhoods (id, district, name, borough, lat, lon, source_url, verified_at) "
            "VALUES (?, ?, ?, 'manhattan', ?, ?, 'https://example.org', '2026-11-24')",
            (neighborhood_id, district, name, lat, lon),
        )
    for alias, neighborhood_id in ALIASES:
        connection.execute(
            "INSERT INTO place_aliases (alias, neighborhood_id, source_url, verified_at) "
            "VALUES (?, ?, 'https://example.org', '2026-11-24')",
            (alias, neighborhood_id),
        )


FREE = 0
UNKNOWN = None


def add_landmark(connection, name, neighborhood_id):
    connection.execute(
        "INSERT INTO venues (source, source_id, name, neighborhood_id, category, source_url) "
        "VALUES ('wikivoyage', ?, ?, ?, 'museum', 'https://example.org')",
        (name + neighborhood_id, name, neighborhood_id),
    )


def add_event(connection, title, category, neighborhood_id, start_min, end_min, drop_in=False, price_cents=FREE, date=SATURDAY, image_url=None, price_max_cents=None):
    """A Parks event. Prices default to free, stated by the listing, so a strict budget can use them."""
    visit_min = None
    if drop_in:
        visit_min = 60
    basis = None
    if price_cents is not None:
        basis = "The listing says: \"This event is free.\"" if price_cents == 0 else "Listed price"
    cursor = connection.execute(
        "INSERT INTO events (source, source_event_id, title, category, neighborhood_id, date, start_min, end_min, "
        "drop_in, visit_min, list_price_cents, price_max_cents, price_basis, image_url, source_url, fetched_at, dedupe_key, embedding) "
        "VALUES ('nyc_parks', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '2026-11-24T01:00:00-05:00', ?, ?)",
        (
            title + date + str(start_min),
            title,
            category,
            neighborhood_id,
            date,
            start_min,
            end_min,
            int(drop_in),
            visit_min,
            price_cents,
            price_max_cents,
            basis,
            image_url,
            "https://example.org/" + title.replace(" ", "-"),
            title + date + str(start_min),
            vector_to_blob(unit_vector()),
        ),
    )
    return "evt:" + str(cursor.lastrowid)


def seeded_store(path):
    connection = db.connect(path)
    db.create_schema(connection)
    add_neighborhoods(connection)
    ids = {
        "jazz_brunch": add_event(connection, "Jazz Brunch", "music", "mn-02", 660, 750, image_url="https://example.org/jazz.jpg"),
        "jazz_brunch_again": add_event(connection, "Jazz Brunch", "music", "mn-02", 1080, 1170),
        "chelsea_market": add_event(connection, "Chelsea Market Walk", "market_food", "mn-04", 600, 1080, drop_in=True),
        "evening_comedy": add_event(connection, "Evening Comedy", "comedy", "mn-05", 1140, 1230, price_cents=1500),
        "gallery_talk": add_event(connection, "Gallery Talk", "art", "mn-07", 840, 900),
        "late_jazz": add_event(connection, "Late Jazz Set", "music", "mn-05", 675, 735, price_cents=1000),
        "park_tour": add_event(connection, "Park Tour", "tour_talk", "mn-07", 930, 990),
        "sketching": add_event(connection, "Open Sketching", "art", "mn-02", 600, 1080, drop_in=True),
        "poetry": add_event(connection, "Poetry Reading", "other", "mn-05", 1150, 1210, price_cents=UNKNOWN),
        "sunday_late_show": add_event(connection, "Late Show", "comedy", "mn-05", 1380, 1440, date=SUNDAY),
    }
    connection.commit()
    return connection, ids


class FakeModel:
    def __init__(self, replies):
        self.replies = replies
        self.calls = []
        self.prompts = []

    def generate(self, prompt, schema, tier):
        self.calls.append(schema.__name__)
        self.prompts.append((schema.__name__, prompt))
        reply = self.replies.get(schema.__name__)
        if reply is None or reply == "fail":
            raise ModelCallFailed("503 UNAVAILABLE")
        if callable(reply):
            reply = reply(prompt)
        return schema.model_validate(reply)

    def last_prompt(self, schema_name):
        found = None
        for name, prompt in self.prompts:
            if name == schema_name:
                found = prompt
        return found

    def count(self, schema_name):
        total = 0
        for name in self.calls:
            if name == schema_name:
                total = total + 1
        return total


def no_embedding(queries):
    raise AssertionError("no interests were given, so nothing should be embedded")


PLAN_GUARD = {"reason": "The user wants a plan.", "safety": "ok", "route": "plan"}


def patch(**overrides):
    values = {
        "dates": [{"iso": SATURDAY, "weekday": "saturday", "phrase": "Saturday"}],
        "window": {"start": "10:00", "end": "21:00"},
        "start_location": "near Times Square",
        "budget_usd": 100,
        "budget_no_limit": None,
        "eligibility": None,
        "age_band": None,
        "interests": None,
        "include_nightlife": None,
        "pace": None,
        "change": None,
    }
    values.update(overrides)
    return values


def selection(ids):
    return {
        "reason": "A varied Saturday.",
        "slots": [
            {"pick": ids["jazz_brunch"], "alternatives": [ids["late_jazz"], ids["sketching"]]},
            {"pick": ids["gallery_talk"], "alternatives": [ids["park_tour"]]},
            {"pick": ids["evening_comedy"], "alternatives": [ids["poetry"]]},
        ],
    }
