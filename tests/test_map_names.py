from reference.osm import place_name
from resolve import Resolver, swapped_digits
from store import MemoryStore
from streets import parse_location

BOUNDS = (28.0, -82.0, 29.0, -80.0)


def resolver(points):
    return Resolver(MemoryStore(points=points), "test", BOUNDS)


def test_exact_address_carries_the_osm_name():
    pts = [("county", "ALAFAYA TRL", "N", 4294, 28.6, -81.2082),
           ("osm", "ALAFAYA TRL", "N", 4294, 28.60001, -81.20821, "McDonald's")]
    res = resolver(pts).resolve(parse_location("4294 ALAFAYA TRAIL N"))
    assert res.precision == "exact" and res.method == "county address" and res.name == "McDonald's"


def test_several_names_at_one_address_give_none():
    pts = [("osm", "MAIN ST", "", 100, 28.5, -81.5, "Subway"), ("osm", "MAIN ST", "", 100, 28.5, -81.5, "Walgreens")]
    assert resolver(pts).resolve(parse_location("100 MAIN ST")).name is None


def test_a_far_away_name_is_not_used():
    pts = [("county", "MAIN ST", "", 100, 28.5, -81.5), ("osm", "MAIN ST", "", 100, 28.52, -81.5, "Far Shop")]
    assert resolver(pts).resolve(parse_location("100 MAIN ST")).name is None


def test_block_guesses_have_no_name():
    pts = [("osm", "MAIN ST", "", 100, 28.5, -81.5, "Shop"), ("osm", "MAIN ST", "", 120, 28.5, -81.5, "Shop")]
    assert resolver(pts).resolve(parse_location("[100 - 199] MAIN ST")).name is None


def test_osm_name_tag_filter():
    assert place_name({"name": "McDonald's", "addr:street": "North Alafaya Trail"}) == "McDonald's"
    assert place_name({"name": "4294 North Alafaya Trail"}) is None
    assert place_name({"name": "North Alafaya Trail", "addr:street": "North Alafaya Trail"}) is None
    assert place_name({}) is None


def test_swapped_digits():
    assert swapped_digits(4021) == [4201, 4012]
    assert swapped_digits(1000) == []
    assert swapped_digits(7) == []
