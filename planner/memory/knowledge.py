import datetime
import json

NOVEMBER = 11
THURSDAY = 3
CLOSURE_DAYS = {(12, 25): "Christmas Day", (1, 1): "New Year's Day"}
EARLY_CLOSING_DAYS = {(12, 24): "Christmas Eve", (12, 31): "New Year's Eve"}
OPEN_AIR = "outdoors"


def thanksgiving(year):
    first = datetime.date(year, NOVEMBER, 1)
    first_thursday = first + datetime.timedelta(days=(THURSDAY - first.weekday()) % 7)
    return first_thursday + datetime.timedelta(weeks=3)


def closure_day_name(plan_date):
    """The name of a holiday when most museums and indoor venues close, or None."""
    if plan_date == thanksgiving(plan_date.year):
        return "Thanksgiving"
    return CLOSURE_DAYS.get((plan_date.month, plan_date.day))


def early_closing_day_name(plan_date):
    return EARLY_CLOSING_DAYS.get((plan_date.month, plan_date.day))


def load_neighborhoods(connection):
    neighborhoods = {}
    for row in connection.execute("SELECT id, name, borough, lat, lon FROM neighborhoods"):
        neighborhoods[row["id"]] = dict(row)
    return neighborhoods


def events_on(connection, plan_date):
    return connection.execute(
        "SELECT id, title, category, tags, neighborhood_id, start_min, end_min, drop_in, visit_min, "
        "list_price_cents, min_age, image_url, source, source_url, fetched_at, embedding, location_text, sold_out "
        "FROM events WHERE date = ?",
        (plan_date.isoformat(),),
    ).fetchall()


VENUE_FIELDS = (
    "venues.id, venues.name, venues.category, venues.neighborhood_id, venues.visit_min, venues.admission_cents, "
    "venues.min_age, venues.image_url, venues.source, venues.source_id, venues.source_url, venues.url, "
    "venues.verified_at, venues.embedding, venues.summary, venues.address"
)


def visitable_venues_open_on(connection, plan_date):
    """Visitable venues with their hours on one date: the weekly hours, replaced by a date exception when there is one.
    On a holiday when most indoor places close, such as Christmas Day, an indoor venue is open only when its hours
    for that date were checked and recorded as an exception; open-air places keep their weekly hours."""
    day = plan_date.isoformat()
    venues = connection.execute(
        "SELECT " + VENUE_FIELDS + " FROM venues WHERE venues.visitable = 1 "
        "AND (venues.hours_valid_from IS NULL OR venues.hours_valid_from <= ?) "
        "AND (venues.hours_valid_to IS NULL OR venues.hours_valid_to >= ?)",
        (day, day),
    ).fetchall()
    weekly = {}
    for row in connection.execute("SELECT venue_id, open_min, close_min FROM venue_hours WHERE weekday = ?", (plan_date.weekday(),)):
        weekly[row["venue_id"]] = (row["open_min"], row["close_min"])
    exceptions = {}
    for row in connection.execute("SELECT venue_id, open_min, close_min FROM venue_hour_exceptions WHERE date = ?", (day,)):
        exceptions[row["venue_id"]] = (row["open_min"], row["close_min"])
    closure_day = closure_day_name(plan_date) is not None
    open_venues = []
    for venue in venues:
        if closure_day and venue["category"] != OPEN_AIR and venue["id"] not in exceptions:
            continue
        hours = exceptions.get(venue["id"], weekly.get(venue["id"]))
        if hours is None or hours[0] is None:
            continue
        values = dict(venue)
        values["open_min"], values["close_min"] = hours
        open_venues.append(values)
    return open_venues


def listed_places(connection):
    """Every visitable venue and every event title in the store, with the words that describe it."""
    places = []
    for row in connection.execute("SELECT name, category, summary FROM venues WHERE visitable = 1 ORDER BY id"):
        places.append((row["name"], row["category"] + " " + (row["summary"] or ""), True))
    for row in connection.execute("SELECT title, category, tags FROM events GROUP BY title ORDER BY MIN(id)"):
        places.append((row["title"], row["category"] + " " + " ".join(json.loads(row["tags"])), False))
    return places
