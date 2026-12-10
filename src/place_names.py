"""Names for UCF locations ("Garage A", "UCF Main Campus") from a list of campus addresses.

Ported from the monorepo's address_to_place: an address gets a name when every word of a listed
address is within one typo of some word in it, in any order, and house numbers match exactly.
The list is src/data/ucf_place_names.json (address -> name), carried over from the monorepo's
locations.json; add campus buildings there.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).parent / "data"

_SUBSTITUTIONS = (
    (r" W ", " WEST "), (r" E ", " EAST "), (r" N ", " NORTH "), (r" S ", " SOUTH "),
    (r"BLD", "BLVD"), (r" ?(?: AND |/) ?", " & "),
)


@lru_cache(maxsize=None)
def _names(filename: str) -> tuple[tuple[tuple[str, ...], str], ...]:
    entries = json.loads((DATA / filename).read_text(encoding="utf-8"))
    return tuple((tuple(_tokens(address)), name) for address, name in entries.items())


def _tokens(address: str) -> list[str]:
    text = f" {address.upper().replace('.', '')} "
    for pattern, replacement in _SUBSTITUTIONS:
        text = re.sub(pattern, replacement, text)
    return text.split()


def within_one_edit(a: str, b: str) -> bool:
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    # one substitution, or one insertion into the shorter word
    return a[i + 1:] == b[i + 1:] if len(a) == len(b) else a[i:] == b[i + 1:]


def place_name(address: str, filename: str = "ucf_place_names.json") -> str | None:
    words = _tokens(address)
    if not words:
        return None
    for listed, name in _names(filename):
        if words[0][0].isdigit() and listed[0][0].isdigit() and words[0] != listed[0]:
            continue
        if all(any(within_one_edit(token, word) for word in words) for token in listed):
            return name
    return None
