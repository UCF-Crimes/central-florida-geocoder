"""UCF PD's free-typed addresses: typos, odd word order, unit prefixes, names without a street type."""
import pytest

from resolve import Resolver, Segment, _typo
from store import MemoryStore
from streets import parse_location, street_key

AREA = (28.0, -82.0, 29.0, -81.0)
CAMPUS = ((28.6024, -81.2001),)


@pytest.mark.parametrize("a, b", [
    ("GEMINI N BLVD", "N GEMINI BLVD"),          # direction before the type
    ("RESEARCH PKWY PKWY", "RESEARCH PKWY"),     # the same type twice
    ("PARRAMORE AV AVE", "PARRAMORE AVE"),
    ("KING'S KNIGHT WAY", "KINGS KNIGHT WAY"),   # apostrophe
    ("CENTRAL FL BLVD", "CENTRAL FLORIDA BLVD"),
])
def test_same_street(a, b):
    assert street_key(a) == street_key(b)


@pytest.mark.parametrize("name", ["HOME RUN CT", "VISTA COVE LN", "NONA WEST BLVD", "KEY WEST WAY"])
def test_name_words_are_kept(name):
    assert street_key(name).dirs == ""


def test_unit_number_in_front():
    loc = parse_location("101 3740 LIBRA DR")
    assert (loc.kind, loc.number, loc.street) == ("address", 3740, "LIBRA DR")


def test_typeless_names():
    assert parse_location("ALAFAYA / CENTAURUS").kind == "intersection"
    assert parse_location("4403 KNIGHTS VICTORY").kind == "address"
    for place in ("B8 PARKING LOT", "MEMORY MALL", "RAMP/S JOHN YOUNG PKWY"):
        assert parse_location(place).kind == "place"


@pytest.mark.parametrize("a, b, ok", [
    ("MESA", "MENSA", True), ("UNIVERISTY", "UNIVERSITY", True), ("AQUARUS", "AQUARIUS", True),
    ("CENTARUS", "CENTAURUS", True), ("BEAR", "BEARD", True), ("PINE", "LINE", False), ("OAK", "OAKS", False),
])
def test_typo(a, b, ok):
    assert _typo(a, b) is ok


def ucf(**data):
    return Resolver(MemoryStore(**data), "ucf", AREA, CAMPUS, 3000, 5000)


def test_misspelt_street_near_campus_is_corrected():
    seg = Segment("county", "", 4200, 4298, ((28.605, -81.20), (28.606, -81.20)))
    res = ucf(segments=[("county", "MENSA LN", seg)]).resolve(parse_location("4291 MESA LN"))
    assert res and res.method.endswith("read as MENSA LN")


def test_wrong_street_type_is_corrected():
    seg = Segment("county", "", 4200, 4298, ((28.605, -81.20), (28.606, -81.20)))
    res = ucf(segments=[("county", "MENSA LN", seg)]).resolve(parse_location("4291 MENSA BLVD"))
    assert res and "MENSA LN" in res.method


def test_correction_must_land_near_campus():
    far = Segment("county", "", 4200, 4298, ((28.90, -81.80), (28.91, -81.80)))
    assert ucf(segments=[("county", "MENSA LN", far)]).resolve(parse_location("4291 MESA LN")) is None


def test_typeless_intersection_needs_a_real_crossing():
    seg = Segment("county", "", None, None, ((28.5, -81.5), (28.51, -81.5)))
    r = Resolver(MemoryStore(segments=[("county", "CHURCH ST", seg)]), "orlando", AREA)
    assert r.resolve(parse_location("CHURCH / RIO GRANDE")) is None
    assert r.resolve(parse_location("CHURCH ST / RIO GRANDE AVE")).precision == "street"
