"""Turn a parsed location into coordinates, trying the most precise method first.

Order for every source:
  1. known places (our own list, exact text first)
  2. address points: an exact address, or the middle address of a block
  3. house-number ranges on street segments (county, then TIGER), interpolated along the street
  4. intersections: a point both streets share, else where they pass within CROSSING_SLACK_M
  5. the street itself
Sources are tried county first, then OpenStreetMap and TIGER. A result outside the source's area
is thrown away and the next method is tried, so a bad match can't put a campus lot in Illinois.

With ``near_m`` (UCF), a location that isn't found, or lands farther than that from every campus,
is tried again with near-miss street names: one typo (MESA LN -> MENSA LN), another street type
(MENSA BLVD -> MENSA LN), or no written direction (PINE ST SW -> W PINE ST). A corrected result
near a campus wins; otherwise the original stands, since some UCF reports really are off campus.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from functools import cached_property
from typing import Protocol

from places import Place, for_source, matching
from streets import STREET_TYPES, ParsedLocation, StreetKey, looks_like_street, street_key

CROSSING_SLACK_M = 30
_RANK = {"place": 0, "exact": 1, "block": 2, "intersection": 3, "street": 4}
POINT_SOURCES = ("county", "osm")
RANGE_SOURCES = ("county", "tiger")
STREET_SOURCES = ("county", "osm", "tiger")


@dataclass(frozen=True)
class Segment:
    source: str
    dirs: str
    number_lo: int | None
    number_hi: int | None
    coords: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class Result:
    lat: float
    lng: float
    precision: str  # exact | block | intersection | street | place
    method: str     # e.g. "county address", "tiger range", "osm crossing", "place 12"


class Store(Protocol):
    def places(self) -> list: ...
    def points(self, core: str, lo: int, hi: int) -> list[tuple[str, str, int, float, float]]: ...
    def segments(self, core: str) -> list[Segment]: ...
    def nodes(self, core: str) -> list[tuple[str, str, str, float, float]]: ...
    def street_cores(self) -> set[str]: ...


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    (lat1, lng1), (lat2, lng2) = a, b
    p = math.radians
    h = math.sin(p(lat2 - lat1) / 2) ** 2 + math.cos(p(lat1)) * math.cos(p(lat2)) * math.sin(p(lng2 - lng1) / 2) ** 2
    return 12_742_000 * math.asin(math.sqrt(h))


def matching_dirs(wanted: str, available: set[str]) -> set[str]:
    """Which stored directions to accept for a street written with ``wanted`` directions.

    Exact match first; else the street stored without a direction; else, when the street exists
    with only one direction (or none was asked for), accept it. "N ORANGE AVE" must not match
    "S ORANGE AVE" when both exist.
    """
    if not wanted:  # no direction written: any street of that name (the campus loop is Gemini Blvd N/S/E/W)
        return set(available)
    if wanted in available:
        return {wanted}
    if "" in available:
        return {""}
    if len(available) == 1:
        return set(available)
    return set()


def _typo(a: str, b: str) -> bool:
    """A misspelling, not another word: one edit for short words, two for long ones; a swap of two
    neighbouring letters counts as one edit."""
    if min(len(a), len(b)) < 4 or a[0] != b[0]:
        return False
    limit = 1 if max(len(a), len(b)) < 7 else 2
    if abs(len(a) - len(b)) > limit:
        return False
    previous_row, row = None, list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        before, previous_row, row = previous_row, row, [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            row[j] = min(previous_row[j] + 1, row[j - 1] + 1, previous_row[j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                row[j] = min(row[j], before[j - 2] + 1)
    return row[-1] <= limit


def interpolate(coords: tuple[tuple[float, float], ...], t: float) -> tuple[float, float]:
    if len(coords) == 1:
        return coords[0]
    legs = [distance_m(coords[i], coords[i + 1]) for i in range(len(coords) - 1)]
    goal = sum(legs) * min(max(t, 0.0), 1.0)
    for i, leg in enumerate(legs):
        if goal <= leg or i == len(legs) - 1:
            f = goal / leg if leg else 0.0
            (a_lat, a_lng), (b_lat, b_lng) = coords[i], coords[i + 1]
            return a_lat + f * (b_lat - a_lat), a_lng + f * (b_lng - a_lng)
        goal -= leg
    return coords[-1]


class Resolver:
    def __init__(self, store: Store, applies_to: str, bounds: tuple[float, float, float, float],
                 anchors: tuple[tuple[float, float], ...] = (), street_radius_m: float | None = None,
                 near_m: float | None = None):
        self.store = store
        self.near_m = near_m
        self.applies_to = applies_to
        self.bounds = bounds    # south, west, north, east
        self.anchors = anchors  # e.g. UCF campuses: among same-named streets, prefer the nearest
        # A street-only guess farther than this from every anchor is more likely a different
        # street of the same name than the right one, so it isn't used.
        self.street_radius_m = street_radius_m

    def _near(self, lat: float, lng: float) -> float:
        return min((distance_m((lat, lng), a) for a in self.anchors), default=0.0)

    def inside(self, lat: float, lng: float) -> bool:
        s, w, n, e = self.bounds
        return s <= lat <= n and w <= lng <= e

    def resolve(self, loc: ParsedLocation) -> Result | None:
        result = self._resolve(loc)
        if not self.near_m or not self.anchors or loc.kind not in ("address", "block", "street", "intersection"):
            return result
        if result and (result.precision == "place" or self._near(result.lat, result.lng) <= self.near_m):
            return result
        for alternative, note in self._spellings(loc):
            corrected = self._resolve(alternative)
            if corrected and self._near(corrected.lat, corrected.lng) <= self.near_m \
                    and (not result or _RANK[corrected.precision] <= _RANK[result.precision]):
                return replace(corrected, method=f"{corrected.method}, read as {note}")
        return result

    def _resolve(self, loc: ParsedLocation) -> Result | None:
        for attempt in self._attempts(loc):
            result = attempt()
            if not result or not self.inside(result.lat, result.lng):
                continue
            if result.precision == "street" and self.street_radius_m and self.anchors \
                    and self._near(result.lat, result.lng) > self.street_radius_m:
                continue
            return result
        return None

    # ---- near-miss street names ------------------------------------------------------------
    @cached_property
    def _cores(self) -> dict[int, list[str]]:
        by_words: dict[int, list[str]] = {}
        for core in self.store.street_cores():
            by_words.setdefault(len(core.split()), []).append(core)
        return by_words

    def _near_misses(self, street: str) -> list[str]:
        """Street names in the map data one small slip away from ``street``, written with its directions."""
        key = street_key(street)
        words = key.core.split()
        found: list[tuple[int, str]] = []  # (slips, name): fewest slips first
        if key.dirs:
            found.append((0, key.core))  # the direction written may be wrong or missing from the map data
        cores = self._cores
        types = set(STREET_TYPES.values())
        typed = words[-1] in types
        squashed = key.core.replace(" ", "")
        for n in {len(words) - 1, len(words), len(words) + 1}:
            for core in cores.get(n, []):
                if core == key.core:
                    continue
                other = core.split()
                if not other:
                    continue
                if core.replace(" ", "") == squashed:
                    found.append((1, core))  # HOMERUN CT -> HOME RUN CT
                    continue
                if not typed and other[-1] in types:
                    other = other[:-1]  # no type written: PEGASUS -> PEGASUS DR
                if len(other) != len(words):
                    continue
                slips = 0
                for i, (a, b) in enumerate(zip(words, other)):
                    if a == b:
                        continue
                    if typed and i == len(words) - 1 and a in types and b in types:
                        slips += 1  # another street type: MENSA BLVD -> MENSA LN
                    elif _typo(a, b):
                        slips += 1  # MESA -> MENSA, UNIVERISTY -> UNIVERSITY
                    else:
                        slips = 99
                if slips <= 2 and slips < len(words):  # at least one word must be right
                    found.append((slips, core))
        dirs = f" {key.dirs}" if key.dirs else ""
        ordered = dict.fromkeys(core for _, core in sorted(found, key=lambda f: f[0]))
        return [core if core == key.core else f"{core}{dirs}" for core in ordered]

    def _spellings(self, loc: ParsedLocation):
        streets = self._near_misses(loc.street) if loc.street else []
        crosses = self._near_misses(loc.cross_street) if loc.cross_street else []
        for name in streets:
            yield replace(loc, street=name), name
        for name in crosses:
            yield replace(loc, cross_street=name), name
        for a in streets[:3]:  # both names slipped: ALAFAYA / CENTARUS
            for b in crosses[:3]:
                yield replace(loc, street=a, cross_street=b), f"{a} & {b}"

    def _attempts(self, loc: ParsedLocation):
        yield lambda: self._known(loc)
        if loc.kind == "address":
            yield lambda: self._address(street_key(loc.street), loc.number)
            yield lambda: self._range(street_key(loc.street), loc.number, "block")
            yield lambda: self._street(street_key(loc.street))
        elif loc.kind == "block":
            yield lambda: self._block_points(street_key(loc.street), loc.number, loc.number_hi)
            yield lambda: self._range(street_key(loc.street), (loc.number + loc.number_hi) // 2, "block")
            yield lambda: self._street(street_key(loc.street))
        elif loc.kind == "intersection":
            yield lambda: self._crossing(street_key(loc.street), street_key(loc.cross_street))
            if not (looks_like_street(loc.street) and looks_like_street(loc.cross_street)):
                # A name written without its type (CHURCH / RIO GRANDE) is only trusted where the two
                # streets actually meet; the middle of some street called Church could be miles off.
                return
            # Like the old geocoder: cross street first, as the main road is usually listed first
            # and a long main road's middle can be miles from the intersection.
            yield lambda: self._street(street_key(loc.cross_street))
            yield lambda: self._street(street_key(loc.street))
        elif loc.kind == "street":
            yield lambda: self._street(street_key(loc.street))

    # ---- methods ----------------------------------------------------------------------------
    @cached_property
    def places(self) -> list[Place]:
        return for_source(self.store.places(), self.applies_to)

    def _known(self, loc: ParsedLocation) -> Result | None:
        located, _ = matching(self.places, loc.text)
        return Result(located.lat, located.lng, "place", f"place {located.id}") if located else None

    def _points(self, key: StreetKey, lo: int, hi: int, source: str):
        rows = [r for r in self.store.points(key.core, lo, hi) if r[0] == source]
        ok = matching_dirs(key.dirs, {r[1] for r in rows})
        return sorted((r for r in rows if r[1] in ok), key=lambda r: r[2])

    def _address(self, key: StreetKey, number: int) -> Result | None:
        for source in POINT_SOURCES:
            if rows := self._points(key, number, number, source):
                best = min(rows, key=lambda r: self._near(r[3], r[4]))
                return Result(best[3], best[4], "exact", f"{source} address")
        return None

    def _block_points(self, key: StreetKey, lo: int, hi: int) -> Result | None:
        for source in POINT_SOURCES:
            if rows := self._points(key, lo, hi, source):
                if self.anchors:
                    first = min(rows, key=lambda r: self._near(r[3], r[4]))
                    rows = [r for r in rows if distance_m((r[3], r[4]), (first[3], first[4])) < 1000]
                middle = rows[len(rows) // 2]
                return Result(middle[3], middle[4], "block", f"{source} block addresses")
        return None

    def _segments(self, key: StreetKey, sources) -> list[Segment]:
        segs = [s for s in self.store.segments(key.core) if s.source in sources]
        ok = matching_dirs(key.dirs, {s.dirs for s in segs})
        return [s for s in segs if s.dirs in ok]

    def _range(self, key: StreetKey, number: int, precision: str) -> Result | None:
        segs = self._segments(key, RANGE_SOURCES)
        for source in RANGE_SOURCES:
            hits = []
            for seg in segs:
                if seg.source == source and seg.number_lo is not None and seg.number_lo <= number <= seg.number_hi:
                    span = seg.number_hi - seg.number_lo
                    hits.append(interpolate(seg.coords, (number - seg.number_lo) / span if span else 0.5))
            if hits:
                lat, lng = min(hits, key=lambda c: self._near(*c))
                return Result(lat, lng, precision, f"{source} range")
        return None

    def _crossing(self, a: StreetKey, b: StreetKey) -> Result | None:
        def nodes(key):
            rows = self.store.nodes(key.core)
            ok = matching_dirs(key.dirs, {r[1] for r in rows})
            return [r for r in rows if r[1] in ok]

        na, nb = nodes(a), nodes(b)
        if not na or not nb:
            return None
        shared = {r[2] for r in na}
        for source in STREET_SOURCES:
            hits = [r for r in nb if r[0] == source and r[2] in shared]
            if hits:
                r = min(hits, key=lambda h: self._near(h[3], h[4]))
                return Result(r[3], r[4], "intersection", f"{source} crossing")
        # Divided roads and slightly misaligned data: accept the closest approach within the slack.
        cell = lambda lat, lng: (round(lat / 0.0005), round(lng / 0.0005))  # ~50 m grid
        grid: dict[tuple[int, int], list] = {}
        for rb in nb:
            grid.setdefault(cell(rb[3], rb[4]), []).append(rb)
        best = None
        for ra in na:
            ci, cj = cell(ra[3], ra[4])
            for rb in (r for di in (-1, 0, 1) for dj in (-1, 0, 1) for r in grid.get((ci + di, cj + dj), ())):
                d = distance_m((ra[3], ra[4]), (rb[3], rb[4]))
                if d <= CROSSING_SLACK_M:
                    mid = ((ra[3] + rb[3]) / 2, (ra[4] + rb[4]) / 2)
                    rank = (self._near(*mid), d)
                    if best is None or rank < best[0]:
                        best = (rank, mid, ra[0])
        return Result(best[1][0], best[1][1], "intersection", f"{best[2]} near crossing") if best else None

    def _street(self, key: StreetKey) -> Result | None:
        for source in STREET_SOURCES:
            coords = [c for s in self._segments(key, (source,)) for c in s.coords]
            if coords and self.anchors:
                lat, lng = min(coords, key=lambda c: self._near(*c))
                return Result(lat, lng, "street", f"{source} street")
            if coords:
                # The street point nearest the street's centre, so it lands on the street itself.
                clat = sum(c[0] for c in coords) / len(coords)
                clng = sum(c[1] for c in coords) / len(coords)
                lat, lng = min(coords, key=lambda c: (c[0] - clat) ** 2 + (c[1] - clng) ** 2)
                return Result(lat, lng, "street", f"{source} street")
        return None
