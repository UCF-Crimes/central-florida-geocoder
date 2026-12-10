import pytest

from streets import StreetKey, parse_location, street_key


@pytest.mark.parametrize("a, b", [
    ("601 LIVINGSTON ST W"[4:], "W Livingston St"),
    ("West Livingston Street", "LIVINGSTON ST W"),
    ("GEMINI BLD N", "Gemini Blvd N"),
    ("N ORANGE BLOSSOM TRL", "North US 441"),
    ("EAST-WEST EXPRESSWAY", "SR408"),
    ("STATE ROAD 436", "Semoran Boulevard"),
    ("First Street", "1ST ST"),
])
def test_same_street(a, b):
    assert street_key(a) == street_key(b)


def test_directions_kept_apart():
    assert street_key("N ORANGE AVE") != street_key("S ORANGE AVE")
    assert street_key("N ORANGE AVE") == StreetKey("ORANGE AVE", "N")


@pytest.mark.parametrize("text, kind, number, hi, street, cross", [
    ("5500 BLOCK ESTABROOK WOODS DR", "block", 5500, 5599, "ESTABROOK WOODS DR", None),
    ("2500BLK E WASHINGTON ST", "block", 2500, 2599, "E WASHINGTON ST", None),
    ("[5401 - 5550] PATRICIA DRIVE", "block", 5401, 5550, "PATRICIA DRIVE", None),
    ("[UNK] HATHERTON CIR", "street", None, None, "HATHERTON CIR", None),
    ("BON AIR DRIVE/SILVER STAR ROAD", "intersection", None, None, "BON AIR DRIVE", "SILVER STAR ROAD"),
    ("GEMINI BLVD AND UNIVERSITY BLVD", "intersection", None, None, "GEMINI BLVD", "UNIVERSITY BLVD"),
    ("GEMINI BLVD. / SCORPIUS ST.", "intersection", None, None, "GEMINI BLVD", "SCORPIUS ST"),
    ("12101 CHALLENGER PKWY", "address", 12101, None, "CHALLENGER PKWY", None),
    ("1217\xa0SOUTHSTATION PLACE", "address", 1217, None, "SOUTHSTATION PLACE", None),
    ("B8 PARKING LOT", "place", None, None, None, None),
    ("GOAA AS1", "place", None, None, None, None),
    ("Restricted Address", "unmappable", None, None, None, None),
    ("1 BLOCK", "unmappable", None, None, None, None),
    (None, "unmappable", None, None, None, None),
])
def test_parse(text, kind, number, hi, street, cross):
    p = parse_location(text)
    assert (p.kind, p.number, p.number_hi, p.street, p.cross_street) == (kind, number, hi, street, cross)


def test_display():
    assert parse_location("[5401 - 5550] PATRICIA DRIVE").display() == "5401 block of Patricia Drive"
    assert parse_location("W ROBINSON ST / N GARLAND AVE").display() == "W Robinson St & N Garland Ave"
