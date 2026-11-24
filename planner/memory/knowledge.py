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


def visitable_venues_open_on(connection, weekday):
    return connection.execute(
        "SELECT venues.id, venues.name, venues.category, venues.neighborhood_id, venues.visit_min, "
        "venues.admission_cents, venues.min_age, venues.image_url, venues.source, venues.source_url, venues.verified_at, "
        "venues.embedding, venue_hours.open_min, venue_hours.close_min "
        "FROM venues JOIN venue_hours ON venue_hours.venue_id = venues.id "
        "WHERE venues.visitable = 1 AND venue_hours.weekday = ?",
        (weekday,),
    ).fetchall()
