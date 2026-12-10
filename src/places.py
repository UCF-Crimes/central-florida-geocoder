"""Hand-maintained places (the places table): which apply to a location, and in what order.

exact     the cleaned location text equals the pattern
contains  the pattern appears anywhere in it
fuzzy     every word of the pattern is within one typo of a word in the location, in any order,
          and house numbers match exactly; W/E/N/S are spelled out, BLD is read as BLVD and
          " AND " / "/" as "&" (the monorepo's campus address matching)

The most specific place wins: exact, then contains (longest pattern first), then fuzzy (in
table order, as the monorepo's list was).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cached_property

_ORDER = {"exact": 0, "contains": 1, "fuzzy": 2}
_SUBSTITUTIONS = (
    (r" W ", " WEST "), (r" E ", " EAST "), (r" N ", " NORTH "), (r" S ", " SOUTH "),
    (r"BLD", "BLVD"), (r" ?(?: AND |/) ?", " & "),
)


@dataclass(frozen=True)
class Place:
    id: int
    applies_to: str | None
    pattern: str
    match: str
    name: str | None = None
    lat: float | None = None
    lng: float | None = None

    @cached_property
    def words(self) -> tuple[str, ...]:
        return tuple(fuzzy_words(self.pattern))

    def matches(self, text: str, words: list[str]) -> bool:
        pattern = self.pattern.upper()
        if self.match == "exact":
            return text == pattern
        if self.match == "contains":
            return pattern in text
        if not words or not self.words:
            return False
        if words[0][0].isdigit() and self.words[0][0].isdigit() and words[0] != self.words[0]:
            return False
        return all(any(within_one_edit(token, word) for word in words) for token in self.words)


def fuzzy_words(text: str) -> list[str]:
    text = f" {text.upper().replace('.', '')} "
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
    return a[i + 1:] == b[i + 1:] if len(a) == len(b) else a[i:] == b[i + 1:]


def for_source(places, source: str) -> list[Place]:
    """The places that apply to a source, most specific first."""
    mine = [p for p in places if p.applies_to in (None, source)]
    return sorted(mine, key=lambda p: (_ORDER[p.match], -len(p.pattern) if p.match == "contains" else 0, p.id))


def matching(places: list[Place], text: str) -> tuple[Place | None, Place | None]:
    """(place that sets coordinates, place that names it) for a cleaned location text, from a
    for_source() list. One place can be both."""
    words = fuzzy_words(text)
    located = named = None
    for place in places:
        if (located is None and place.lat is not None) or (named is None and place.name):
            if place.matches(text, words):
                if located is None and place.lat is not None:
                    located = place
                if named is None and place.name:
                    named = place
        if located and named:
            break
    return located, named
