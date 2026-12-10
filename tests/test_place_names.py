import pytest

from place_names import place_name, within_one_edit


@pytest.mark.parametrize("address, name", [
    ("12491 UNIVERSITY BLVD", "Garage A"),
    ("4000 CENTRAL FLORIDA BLVD", "UCF Main Campus"),
    ("12491 UNIVERSITY BLD", "Garage A"),          # BLD -> BLVD, as the monorepo did
    ("12491 UNIVERSTY BLVD", "Garage A"),          # one typo
])
def test_listed_addresses(address, name):
    assert place_name(address) == name


def test_house_number_must_match():
    assert place_name("12492 UNIVERSITY BLVD") is None


def test_unlisted():
    assert place_name("1 NOWHERE RD") is None
    assert place_name("") is None


def test_edit_distance():
    assert within_one_edit("BLVD", "BLVD") and within_one_edit("BLVD", "BLV") and within_one_edit("CAT", "CUT")
    assert not within_one_edit("BLVD", "BL") and not within_one_edit("CAT", "DOG")
