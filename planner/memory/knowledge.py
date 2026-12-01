def load_neighborhoods(connection):
    neighborhoods = {}
    for row in connection.execute("SELECT id, name, borough, lat, lon FROM neighborhoods"):
        neighborhoods[row["id"]] = dict(row)
    return neighborhoods


def events_on(connection, plan_date):
    return connection.execute(
        "SELECT id, title, category, tags, neighborhood_id, start_min, end_min, drop_in, visit_min, "
        "list_price_cents, min_age, image_url, source, source_url, fetched_at, embedding "
        "FROM events WHERE date = ?",
        (plan_date.isoformat(),),
    ).fetchall()


VENUE_FIELDS = (
    "venues.id, venues.name, venues.category, venues.neighborhood_id, venues.visit_min, venues.admission_cents, "
    "venues.min_age, venues.image_url, venues.source, venues.source_url, venues.verified_at, venues.embedding, venues.summary"
)


def visitable_venues_open_on(connection, plan_date):
    """Visitable venues with their hours on one date: the weekly hours, replaced by a date exception when there is one."""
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
    open_venues = []
    for venue in venues:
        hours = exceptions.get(venue["id"], weekly.get(venue["id"]))
        if hours is None or hours[0] is None:
            continue
        values = dict(venue)
        values["open_min"], values["close_min"] = hours
        open_venues.append(values)
    return open_venues
