import pytest

from resolve import Resolver, Segment, interpolate, matching_dirs
from places import Place
from store import MemoryStore
from streets import parse_location

AREA = (28.0, -82.0, 29.0, -81.0)


def resolver(**data):
    return Resolver(MemoryStore(**data), "orange", AREA)


def test_exact_address_prefers_county():
    r = resolver(points=[("osm", "MAIN ST", "", 100, 28.51, -81.5), ("county", "MAIN ST", "", 100, 28.5, -81.5)])
    res = r.resolve(parse_location("100 MAIN ST"))
    assert (res.lat, res.precision, res.method) == (28.5, "exact", "county address")


def test_block_uses_middle_address():
    pts = [("county", "OAK RD", "", n, 28.5 + n / 1e5, -81.5) for n in (5401, 5420, 5440, 5460, 5500)]
    res = resolver(points=pts).resolve(parse_location("[5401 - 5550] OAK ROAD"))
    assert res.lat == pytest.approx(28.5 + 5440 / 1e5) and res.precision == "block"


def test_block_falls_back_to_interpolated_range():
    seg = Segment("tiger", "", 5000, 5198, ((28.5, -81.5), (28.6, -81.5)))
    res = resolver(segments=[("tiger", "OAK RD", seg)]).resolve(parse_location("5100 BLOCK OAK RD"))
    assert res.method == "tiger range" and res.lat == pytest.approx(28.5 + 0.1 * (5149 - 5000) / 198, abs=1e-4)


def test_crossing_on_shared_node_and_near_miss():
    nodes = [("osm", "A ST", "", "o1", 28.5, -81.5), ("osm", "B ST", "", "o1", 28.5, -81.5)]
    assert resolver(nodes=nodes).resolve(parse_location("A ST / B ST")).method == "osm crossing"
    near = [("county", "A ST", "", "c1", 28.5, -81.5), ("county", "B ST", "", "c2", 28.5001, -81.5)]  # ~11 m apart
    assert resolver(nodes=near).resolve(parse_location("A ST / B ST")).method == "county near crossing"


def test_out_of_area_result_is_rejected():
    r = resolver(points=[("county", "MAIN ST", "", 100, 40.1, -88.2)])  # Illinois
    assert r.resolve(parse_location("100 MAIN ST")) is None


def test_place_with_coordinates_comes_first():
    r = resolver(places=[Place(7, None, "B8", "contains", "Lot B8", 28.59, -81.2)],
                 points=[("county", "B8", "", 1, 28.0, -81.0)])
    res = r.resolve(parse_location("B8 PARKING LOT"))
    assert (res.precision, res.method, res.lat) == ("place", "place 7", 28.59)


def test_name_only_place_doesnt_move_the_point():
    r = resolver(places=[Place(1, "orange", "100 MAIN ST", "exact", "City Hall")],
                 points=[("county", "MAIN ST", "", 100, 28.5, -81.3)])
    assert r.resolve(parse_location("100 MAIN ST")).method == "county address"


def test_direction_rules():
    assert matching_dirs("N", {"N", "S"}) == {"N"}
    assert matching_dirs("N", {"S", "E"}) == set()
    assert matching_dirs("N", {""}) == {""}
    assert matching_dirs("", {"N", "S", ""}) == {"N", "S", ""}
    assert matching_dirs("W", {"E"}) == {"E"}  # the only street of that name


def test_interpolate_midpoint():
    assert interpolate(((28.0, -81.0), (28.2, -81.0)), 0.5) == pytest.approx((28.1, -81.0), abs=1e-6)


def test_anchor_picks_the_nearby_copy_of_a_street():
    segs = [("county", "GEMINI BLVD", Segment("county", "", None, None, ((28.40, -81.40), (28.41, -81.40)))),
            ("county", "GEMINI BLVD", Segment("county", "N", None, None, ((28.605, -81.20), (28.606, -81.20))))]
    r = Resolver(MemoryStore(segments=segs), "ucf", AREA, anchors=((28.6024, -81.2001),))
    assert r.resolve(parse_location("GEMINI BLVD")).lat == pytest.approx(28.605, abs=0.002)


def test_far_street_guess_is_dropped_for_anchored_sources():
    segs = [("osm", "BLACK KNIGHT WAY", Segment("osm", "", None, None, ((28.691, -81.411), (28.692, -81.411))))]
    r = Resolver(MemoryStore(segments=segs), "ucf", AREA, anchors=((28.6024, -81.2001),), street_radius_m=3000)
    assert r.resolve(parse_location("4513 BLACK KNIGHT WAY")) is None
