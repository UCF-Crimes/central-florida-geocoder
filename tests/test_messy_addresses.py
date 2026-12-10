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


# ---- street aliases, campus check, more UCF spellings -------------------------------------------
NEAR = (28.605, -81.20)   # a point on Main Campus
COCOA = ((28.3866, -80.7586),)


def ucf_full(**data):
    """UCF with Main Campus confirming corrections and Cocoa only as an anchor, as in sources.py."""
    return Resolver(MemoryStore(**data), "ucf", (28.0, -82.0, 29.3, -80.5), CAMPUS + COCOA, 3000, 5000, CAMPUS)


@pytest.mark.parametrize("a, b", [("ALAFAYA TR", "ALAFAYA TRL"), ("GEMINI BV", "GEMINI BLVD"), ("GEMINI BLV", "GEMINI BLVD")])
def test_more_abbreviations(a, b):
    assert street_key(a) == street_key(b)


def test_two_streets_separated_by_a_period():
    loc = parse_location("CENTRAL FLORDA BLVD. ALAFAYA TRL.")
    assert (loc.kind, loc.street, loc.cross_street) == ("intersection", "CENTRAL FLORDA BLVD", "ALAFAYA TRL")


@pytest.mark.parametrize("a, b", [("PIXYS", "PYXIS"), ("GENIMI", "GEMINI"), ("NIGHT", "KNIGHT")])
def test_more_typos(a, b):
    assert _typo(a, b)


def test_correction_near_cocoa_does_not_count():
    seg = Segment("osm", "W", None, None, ((28.39, -80.76), (28.391, -80.76)))  # Plaza Pkwy W, by Cocoa
    r = ucf_full(segments=[("osm", "PLZ PKWY", seg)])
    assert r.resolve(parse_location("WEST PLAZA BLVD")) is None


def test_street_alias_from_the_table():
    nodes = [("county", "ALAFAYA TRL", "", "n1", *NEAR), ("county", "RESEARCH PKWY", "", "n1", *NEAR)]
    r = ucf_full(nodes=nodes, aliases=[("ucf", "RESEARCH PARK", "RESEARCH PKWY")])
    res = r.resolve(parse_location("ALAFAYA TRAIL & RESEARCH PARK N"))
    assert res.precision == "intersection" and res.method.endswith("via street alias")
    other = Resolver(MemoryStore(nodes=nodes, aliases=[("ucf", "RESEARCH PARK", "RESEARCH PKWY")]), "orange", AREA)
    assert other.resolve(parse_location("ALAFAYA TRAIL & RESEARCH PARK N")) is None  # alias is UCF-only


def test_bare_name_read_as_a_street_near_campus():
    seg = Segment("county", "S", None, None, (NEAR, (28.606, -81.20)))
    assert ucf_full(segments=[("county", "LIBRA DR", seg)]).resolve(parse_location("LIBRA S")).precision == "street"


def test_more_precise_correction_wins():
    """ALAFAYA & CENTRAL FLORDA BLVD: Alafaya alone is near campus, but the corrected crossing is better."""
    seg = Segment("county", "", None, None, (NEAR, (28.606, -81.20)))
    nodes = [("county", "ALAFAYA TRL", "", "n1", *NEAR), ("county", "CENTRAL FLORIDA BLVD", "", "n1", *NEAR)]
    r = ucf_full(segments=[("county", "ALAFAYA TRL", seg), ("county", "CENTRAL FLORIDA BLVD", seg)], nodes=nodes)
    res = r.resolve(parse_location("ALAFAYA TRL / CENTRAL FLORDA BLVD"))
    assert res.precision == "intersection" and "CENTRAL FLORIDA BLVD" in res.method


def test_corrected_intersection_must_be_a_crossing():
    """ALAFAYA / CENTARUS: reading it as Alafaya Ln alone isn't an answer; the crossing is."""
    seg = Segment("county", "", None, None, (NEAR, (28.606, -81.20)))
    nodes = [("county", "ALAFAYA TRL", "", "n1", *NEAR), ("county", "CENTAURUS BLVD", "", "n1", *NEAR)]
    with_crossing = ucf_full(segments=[("county", "ALAFAYA LN", seg), ("county", "ALAFAYA TRL", seg),
                                       ("county", "CENTAURUS BLVD", seg)], nodes=nodes)
    res = with_crossing.resolve(parse_location("ALAFAYA/ CENTARUS"))
    assert res.precision == "intersection" and "CENTAURUS BLVD" in res.method
    no_crossing = ucf_full(segments=[("county", "ALAFAYA LN", seg)])
    assert no_crossing.resolve(parse_location("ALAFAYA/ CENTARUS")) is None


def test_direction_after_the_cross_street_can_belong_to_the_first():
    nodes = [("county", "TERRY AVE", "N", "n1", *NEAR), ("county", "AMELIA ST", "W", "n1", *NEAR)]
    res = ucf_full(nodes=nodes).resolve(parse_location("TERRY / AMELIA N"))
    assert res and res.precision == "intersection"


def test_streets_that_nearly_meet_give_a_street_level_guess():
    a = [("county", "ORION BLVD", "", "a1", 28.605, -81.200)]
    b = [("county", "HOME RUN CT", "", "b1", 28.608, -81.200)]  # ~330 m away
    res = ucf_full(nodes=a + b).resolve(parse_location("ORION BLVD AND HOME RUN CT"))
    assert res.precision == "street" and "apart" in res.method
    far = [("county", "HOME RUN CT", "", "b1", 28.620, -81.200)]  # ~1.7 km
    assert ucf_full(nodes=a + far).resolve(parse_location("ORION BLVD AND HOME RUN CT")) is None


def test_swapped_house_number_digits():
    pts = [("county", "PLZ DR", "E", 4201, *NEAR)]
    res = ucf_full(points=pts).resolve(parse_location("4021 EAST PLAZA DR"))
    assert res.precision == "exact" and "read as #4201" in res.method


def test_swapped_number_must_be_a_real_address():
    # no 4201 point: a block or street guess from a swapped number doesn't count
    seg_only = ucf_full(points=[("county", "PLZ DR", "E", 4250, *NEAR)])
    res = seg_only.resolve(parse_location("4021 EAST PLAZA DR"))
    assert res is None or "#" not in res.method
