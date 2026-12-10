import pytest

from places import Place, for_source, matching, within_one_edit

PLACES = for_source([
    Place(1, "ucf", "12491 UNIVERSITY BLVD", "fuzzy", "Garage A"),
    Place(2, None, "B8", "contains", "Lot B8", 28.59, -81.20),
    Place(3, None, "PARKING", "contains", None, 28.0, -81.0),
    Place(4, "ucf", "B8 PARKING LOT", "exact", "Hercules Lot"),
    Place(5, "orange", "12491 UNIVERSITY BLVD", "exact", "Somewhere else"),
    Place(6, "ucf", "GEMINI BLVD SOUTH", "fuzzy", "near UCF Gym"),
], "ucf")


def ids(text):
    located, named = matching(PLACES, text)
    return (located.id if located else None, named.id if named else None)


@pytest.mark.parametrize("text, expected", [
    ("12491 UNIVERSITY BLVD", (None, 1)),
    ("12491 UNIVERSITY BLD", (None, 1)),      # BLD read as BLVD
    ("12491 UNIVERSTY BLVD", (None, 1)),      # one typo
    ("12492 UNIVERSITY BLVD", (None, None)),  # house numbers must match
    ("B8 PARKING LOT", (3, 4)),               # exact beats contains for the name; the longest contains sets the point
    ("12800 GEMINI BLVD S", (None, 6)),       # S spelled out
])
def test_matching(text, expected):
    assert ids(text) == expected


def test_other_sources_places_ignored():
    assert all(p.applies_to in (None, "ucf") for p in PLACES)


def test_edit_distance():
    assert within_one_edit("BLVD", "BLV") and within_one_edit("CAT", "CUT")
    assert not within_one_edit("BLVD", "BL") and not within_one_edit("CAT", "DOG")
