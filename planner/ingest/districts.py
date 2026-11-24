import json
from functools import lru_cache

from planner.config import DATA_DIR
from planner.ingest.http import get_json

BOUNDARIES_URL = "https://data.cityofnewyork.us/api/geospatial/6ak9-vek3?method=export&format=GeoJSON"
LAND_BOUNDARIES_URL = "https://data.cityofnewyork.us/api/geospatial/5crt-au7u?method=export&format=GeoJSON"
BOUNDARIES_PATH = DATA_DIR / "reference" / "community_districts.geojson"
BOROUGH_BY_CODE_DIGIT = {
    1: "manhattan",
    2: "bronx",
    3: "brooklyn",
    4: "queens",
    5: "staten_island",
}
BOROUGH_CODE_DIGIT = {
    "manhattan": 1,
    "bronx": 2,
    "brooklyn": 3,
    "queens": 4,
    "staten_island": 5,
}


def borough_of_district(district):
    return BOROUGH_BY_CODE_DIGIT[district // 100]


def district_code(borough, board_number):
    return BOROUGH_CODE_DIGIT[borough] * 100 + board_number


# Area-weighted centroid of a polygon ring by the shoelace formula: https://en.wikipedia.org/wiki/Centroid#Of_a_polygon
def ring_area_and_centroid(ring):
    twice_area = 0.0
    weighted_lon = 0.0
    weighted_lat = 0.0
    for index in range(len(ring) - 1):
        lon_a, lat_a = ring[index][0], ring[index][1]
        lon_b, lat_b = ring[index + 1][0], ring[index + 1][1]
        cross = lon_a * lat_b - lon_b * lat_a
        twice_area = twice_area + cross
        weighted_lon = weighted_lon + (lon_a + lon_b) * cross
        weighted_lat = weighted_lat + (lat_a + lat_b) * cross
    if twice_area == 0:
        return 0.0, 0.0, 0.0
    area = twice_area / 2
    return abs(area), weighted_lat / (6 * area), weighted_lon / (6 * area)


def multipolygon_centroid(polygons):
    total_area = 0.0
    total_lat = 0.0
    total_lon = 0.0
    for polygon in polygons:
        for ring_index, ring in enumerate(polygon):
            area, lat, lon = ring_area_and_centroid(ring)
            if ring_index > 0:
                area = -area
            total_area = total_area + area
            total_lat = total_lat + area * lat
            total_lon = total_lon + area * lon
    return round(total_lat / total_area, 5), round(total_lon / total_area, 5)


def features_by_district(geojson):
    features = {}
    for feature in geojson["features"]:
        district = int(feature["properties"]["boro_cd"])
        features[district] = feature
    return features


def download_boundaries():
    boundaries = features_by_district(get_json(BOUNDARIES_URL))
    land_boundaries = features_by_district(get_json(LAND_BOUNDARIES_URL))
    features = []
    for district in sorted(boundaries):
        land_polygons = land_boundaries[district]["geometry"]["coordinates"]
        centroid_lat, centroid_lon = multipolygon_centroid(land_polygons)
        properties = {
            "district": district,
            "borough": borough_of_district(district),
            "land_centroid_lat": centroid_lat,
            "land_centroid_lon": centroid_lon,
        }
        feature = {"type": "Feature", "properties": properties, "geometry": boundaries[district]["geometry"]}
        features.append(feature)
    BOUNDARIES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(BOUNDARIES_PATH, "w", encoding="utf-8") as handle:
        json.dump({"type": "FeatureCollection", "features": features}, handle)


@lru_cache(maxsize=1)
def load_districts():
    if not BOUNDARIES_PATH.exists():
        download_boundaries()
    with open(BOUNDARIES_PATH, encoding="utf-8") as handle:
        geojson = json.load(handle)
    districts = []
    for feature in geojson["features"]:
        districts.append((feature["properties"], feature["geometry"]["coordinates"]))
    return districts


def district_centroids():
    centroids = {}
    for properties, _ in load_districts():
        centroids[properties["district"]] = (properties["land_centroid_lat"], properties["land_centroid_lon"])
    return centroids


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


def district_at(lat, lon):
    if lat is None or lon is None:
        return None
    for properties, polygons in load_districts():
        for polygon in polygons:
            if point_in_polygon(lon, lat, polygon):
                return properties["district"]
    return None


def borough_at(lat, lon):
    district = district_at(lat, lon)
    if district is None:
        return None
    return borough_of_district(district)
