from planner.ingest.boroughs import borough_at, point_in_polygon


def test_point_in_polygon_respects_holes():
    square = [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]
    hole = [[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]]
    polygon = [square, hole]
    assert point_in_polygon(2, 2, polygon)
    assert not point_in_polygon(5, 5, polygon)
    assert not point_in_polygon(11, 5, polygon)


def test_borough_at_known_places():
    assert borough_at(40.7580, -73.9855) == "manhattan"
    assert borough_at(40.6602, -73.9690) == "brooklyn"
    assert borough_at(40.7433, -73.9196) == "queens"
    assert borough_at(40.6895, -74.0445) == "manhattan"
    assert borough_at(40.7178, -74.0431) is None
    assert borough_at(None, -73.9) is None
