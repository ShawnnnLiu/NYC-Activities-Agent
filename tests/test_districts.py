from planner.ingest.districts import (
    borough_at,
    district_at,
    district_centroids,
    district_code,
    multipolygon_centroid,
    point_in_polygon,
)


def test_point_in_polygon_respects_holes():
    square = [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]
    hole = [[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]]
    polygon = [square, hole]
    assert point_in_polygon(2, 2, polygon)
    assert not point_in_polygon(5, 5, polygon)
    assert not point_in_polygon(11, 5, polygon)


def test_centroid_of_a_square_with_a_hole_on_one_side():
    square = [[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]]
    hole = [[2, 0], [4, 0], [4, 4], [2, 4], [2, 0]]
    assert multipolygon_centroid([[square]]) == (2.0, 2.0)
    assert multipolygon_centroid([[square, hole]]) == (2.0, 1.0)


def test_district_at_known_places():
    assert district_at(40.7580, -73.9855) == 105
    assert district_at(40.7812, -73.9665) == 164
    assert district_at(40.6602, -73.9690) == 355
    assert district_at(40.7081, -73.9571) == 301
    assert district_at(40.6929, -74.0026) == 302
    assert district_at(40.7178, -74.0431) is None
    assert district_at(None, -73.9) is None


def test_borough_at_known_places():
    assert borough_at(40.7580, -73.9855) == "manhattan"
    assert borough_at(40.6602, -73.9690) == "brooklyn"
    assert borough_at(40.7433, -73.9196) == "queens"
    assert borough_at(40.6895, -74.0445) == "manhattan"
    assert borough_at(40.7178, -74.0431) is None


def test_district_code_and_land_centroids():
    assert district_code("manhattan", 5) == 105
    assert district_code("brooklyn", 55) == 355
    financial_district_lat, financial_district_lon = district_centroids()[101]
    assert district_at(financial_district_lat, financial_district_lon) == 101
