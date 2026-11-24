import math

EARTH_RADIUS_KM = 6371.0088
# Average New York City subway speed of 17.4 mph: https://en.wikipedia.org/wiki/New_York_City_Subway
AVERAGE_SUBWAY_KMH = 28.0


# Great-circle distance by the haversine formula: https://en.wikipedia.org/wiki/Haversine_formula
def haversine_km(lat_a, lon_a, lat_b, lon_b):
    phi_a = math.radians(lat_a)
    phi_b = math.radians(lat_b)
    delta_phi = math.radians(lat_b - lat_a)
    delta_lambda = math.radians(lon_b - lon_a)
    half_chord = math.sin(delta_phi / 2) ** 2 + math.cos(phi_a) * math.cos(phi_b) * math.sin(delta_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(half_chord))


def lower_bound_transit_minutes(origin, destination):
    distance_km = haversine_km(origin["lat"], origin["lon"], destination["lat"], destination["lon"])
    return distance_km / AVERAGE_SUBWAY_KMH * 60


def table_transit_minutes(connection, origin_id, period):
    minutes_by_destination = {}
    rows = connection.execute(
        "SELECT dest_id, transit_min FROM travel_times WHERE origin_id = ? AND period = ?",
        (origin_id, period),
    )
    for row in rows:
        minutes_by_destination[row["dest_id"]] = row["transit_min"]
    return minutes_by_destination
