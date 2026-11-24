import json
from functools import lru_cache

from planner.config import DATA_DIR
from planner.ingest.http import get_json

BOUNDARIES_URL = "https://data.cityofnewyork.us/api/geospatial/wh2p-dxnf?method=export&format=GeoJSON"
BOUNDARIES_PATH = DATA_DIR / "reference" / "borough_boundaries.geojson"
BOROUGH_KEYS = {
    "Manhattan": "manhattan",
    "Brooklyn": "brooklyn",
    "Bronx": "bronx",
    "Queens": "queens",
    "Staten Island": "staten_island",
}


def download_boundaries():
    geojson = get_json(BOUNDARIES_URL)
    BOUNDARIES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(BOUNDARIES_PATH, "w", encoding="utf-8") as handle:
        json.dump(geojson, handle)


@lru_cache(maxsize=1)
def load_boundaries():
    if not BOUNDARIES_PATH.exists():
        download_boundaries()
    with open(BOUNDARIES_PATH, encoding="utf-8") as handle:
        geojson = json.load(handle)
    boundaries = []
    for feature in geojson["features"]:
        borough = BOROUGH_KEYS[feature["properties"]["boroname"]]
        polygons = feature["geometry"]["coordinates"]
        boundaries.append((borough, polygons))
    return boundaries


# Even-odd ray casting test from W. Randolph Franklin's PNPOLY: https://wrfranklin.org/Research/Short_Notes/pnpoly.html
def point_in_ring(lon, lat, ring):
    inside = False
    previous_lon, previous_lat = ring[-1][0], ring[-1][1]
    for point in ring:
        current_lon, current_lat = point[0], point[1]
        crosses = (current_lat > lat) != (previous_lat > lat)
        if crosses:
            crossing_lon = (previous_lon - current_lon) * (lat - current_lat) / (previous_lat - current_lat) + current_lon
            if lon < crossing_lon:
                inside = not inside
        previous_lon, previous_lat = current_lon, current_lat
    return inside


def point_in_polygon(lon, lat, polygon):
    exterior = polygon[0]
    holes = polygon[1:]
    if not point_in_ring(lon, lat, exterior):
        return False
    for hole in holes:
        if point_in_ring(lon, lat, hole):
            return False
    return True


def borough_at(lat, lon):
    if lat is None or lon is None:
        return None
    for borough, polygons in load_boundaries():
        for polygon in polygons:
            if point_in_polygon(lon, lat, polygon):
                return borough
    return None
