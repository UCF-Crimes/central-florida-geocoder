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
from streets import STREET_TYPES, ParsedLocation, StreetKey, bare_name, looks_like_street, street_key

CROSSING_SLACK_M = 30
NEARBY_STREETS_M = 500  # UCF: an intersection whose streets don't meet in the map data, but come this close
def swapped_digits(number: int) -> list[int]:
    """The number with two neighbouring digits swapped (4021 -> 4201, 4012), no leading zeros."""
    s, out = str(number), []
    for i in range(len(s) - 1):
        t = s[:i] + s[i + 1] + s[i] + s[i + 2:]
        if t != s and t[0] != "0":
            out.append(int(t))
    return out


_RANK = {"place": 0, "exact": 1, "block": 2, "intersection": 3, "street": 4}
# The precision each kind of location can reach; anything worse is worth trying corrections for.
_EXPECTED = {"address": "block", "block": "block", "intersection": "intersection", "street": "street"}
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
    name: str | None = None  # the map data's name for what's at an exact address


class Store(Protocol):
    def places(self) -> list: ...
    def points(self, core: str, lo: int, hi: int) -> list[tuple[str, str, int, float, float, str | None]]: ...
    def segments(self, core: str) -> list[Segment]: ...
    def nodes(self, core: str) -> list[tuple[str, str, str, float, float]]: ...
    def street_cores(self) -> set[str]: ...
    def street_aliases(self) -> list[tuple[str | None, str, str]]: ...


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
    if min(len(a), len(b)) < 4:
        return False
    if a == "K" + b or b == "K" + a:  # KNIGHT written NIGHT
        return True
    if len(a) >= 5 and sorted(a) == sorted(b):  # letters swapped apart: PIXYS -> PYXIS, GENIMI -> GEMINI
        return a[0] == b[0]
    if a[0] != b[0]:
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
                 near_m: float | None = None, near_anchors: tuple[tuple[float, float], ...] = ()):
        self.store = store
        self.near_m = near_m
        self.near_anchors = near_anchors or anchors  # where a corrected spelling must land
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

    @cached_property
    def aliases(self) -> dict[str, str]:
        """Street names this source uses that mean another street, by normalized core (street_aliases)."""
        return {street_key(written).core: means for applies_to, written, means in self.store.street_aliases()
                if applies_to in (None, self.applies_to)}

    def with_aliases(self, loc: ParsedLocation) -> ParsedLocation:
        def swap(name):
            if not name:
                return name
            key = street_key(name)
            means = self.aliases.get(key.core)
            return f"{means} {key.dirs}".strip() if means else name
        street, cross = swap(loc.street), swap(loc.cross_street)
        return replace(loc, street=street, cross_street=cross) if (street, cross) != (loc.street, loc.cross_street) else loc

    def _confirms(self, lat: float, lng: float) -> bool:
        return min((distance_m((lat, lng), a) for a in self.near_anchors), default=0.0) <= self.near_m

    def resolve(self, loc: ParsedLocation) -> Result | None:
        aliased = self.with_aliases(loc)
        result = self._resolve_spellings(aliased)
        if not result and loc.kind == "place" and self.near_m and bare_name(loc.text):
            # A bare name with no street type (LIBRA S, AQUARIUS AGORA S): for UCF, try it as a
            # street, but only keep a result the campus check confirms.
            as_street = self._resolve_spellings(replace(loc, kind="street", street=loc.text))
            if as_street and self._confirms(as_street.lat, as_street.lng):
                result = as_street
        if result and aliased is not loc:
            result = replace(result, method=f"{result.method}, via street alias")
        return result

    def _resolve_spellings(self, loc: ParsedLocation) -> Result | None:
        result = self._resolve(loc)
        if not self.near_m or not self.anchors or loc.kind not in ("address", "block", "street", "intersection"):
            return result
        near = result and (result.precision == "place" or self._near(result.lat, result.lng) <= self.near_m)
        if near and _RANK[result.precision] <= _RANK[_EXPECTED[loc.kind]]:
            return result
        # Not found, far from campus, or less precise than the text asks for (an intersection
        # placed only on one street): a corrected spelling wins if the campus check confirms it,
        # and it is at least as precise (strictly more precise, when the original was near campus).
        for alternative, note in self._spellings(loc):
            corrected = self._resolve(self.with_aliases(alternative))
            if not corrected or not self._confirms(corrected.lat, corrected.lng):
                continue
            if loc.kind == "intersection" and corrected.precision != "intersection":
                continue  # a corrected intersection must be a real crossing, not one of its streets
            if note.startswith("#") and corrected.precision != "exact":
                continue  # a corrected house number must be a real address
            if result and (_RANK[corrected.precision] > _RANK[result.precision]
                           or (near and _RANK[corrected.precision] == _RANK[result.precision])):
                continue
            return replace(corrected, method=f"{corrected.method}, read as {note}")
        if result is None and loc.kind == "intersection":
            return self._streets_nearby(loc)
        return result

    def _streets_nearby(self, loc: ParsedLocation) -> Result | None:
        """No crossing in the map data, but the two streets (as written or read) pass within
        NEARBY_STREETS_M of each other near campus: their closest approach, as a street-level guess."""
        firsts = [loc.street] + self._near_misses(loc.street)[:3]
        seconds = [loc.cross_street] + self._near_misses(loc.cross_street)[:3]
        for a in firsts:
            na = [n for n in self.store.nodes(street_key(a).core) if self._confirms(n[3], n[4])]
            if not na:
                continue
            for b in seconds:
                nb = [n for n in self.store.nodes(street_key(b).core) if self._confirms(n[3], n[4])]
                if not nb:
                    continue
                d, p, q = min(((distance_m((p[3], p[4]), (q[3], q[4])), p, q) for p in na for q in nb),
                              key=lambda t: t[0])
                if d <= CROSSING_SLACK_M:  # they do meet; the written directions just didn't line up
                    return Result((p[3] + q[3]) / 2, (p[4] + q[4]) / 2, "intersection",
                                  f"{p[0]} crossing, read as {street_key(a)} & {street_key(b)}")
                if d <= NEARBY_STREETS_M:
                    return Result((p[3] + q[3]) / 2, (p[4] + q[4]) / 2, "street",
                                  f"{p[0]} streets {d:.0f} m apart: {street_key(a)} & {street_key(b)}")
        return None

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
    def _all_cores(self) -> set[str]:
        return set(self.store.street_cores()) | set(self.aliases)

    @cached_property
    def _cores(self) -> dict[int, list[str]]:
        by_words: dict[int, list[str]] = {}
        for core in self._all_cores:  # aliases too, so AQUARUS DR can be read as the alias AQUARIUS DR
            by_words.setdefault(len(core.split()), []).append(core)
        return by_words

    def _core_distance(self, core: str) -> float:
        """How far a street of that name comes from the nearest campus that confirms corrections."""
        name = self.aliases.get(core, core)
        coords = [c for s in self.store.segments(street_key(name).core) for c in s.coords[::4] + s.coords[-1:]]
        anchors = self.near_anchors or self.anchors
        if not coords or not anchors:
            return float("inf")
        return min(distance_m(c, a) for c in coords for a in anchors)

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
                # At least one word must be right, except a single long name with no type written
                # (GENIMI -> Gemini Blvd), which the campus check still has to confirm.
                if slips <= 2 and (slips < len(words) or (not typed and len(words) == 1 and len(words[0]) >= 5)):
                    found.append((slips, core))
        dirs = f" {key.dirs}" if key.dirs else ""
        # Fewest slips first; among equals, the street nearest campus (ALAFAYA -> Alafaya Trl, not Alafaya Ln).
        ordered = dict.fromkeys(core for _, core in sorted(found, key=lambda f: (f[0], self._core_distance(f[1]))))
        names = [core if core == key.core else f"{core}{dirs}" for core in ordered]
        # A direction spelled out before the type (GEMINI NORTH BLVD), kept as part of the name by
        # street_key because NONA WEST BLVD really is named that; try it as a direction.
        spelled = {"NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W"}
        if len(words) > 2 and words[-2] in spelled and words[-1] in types:
            without = " ".join(words[:-2] + words[-1:])
            if without in self._all_cores:
                names.insert(0, f"{without} {spelled[words[-2]]}")
        # A direction written after a cross street may belong to the other street (TERRY / AMELIA N
        # means N Terry), so also try each candidate without it.
        if key.dirs:
            names += [core for core in ordered if core != key.core and core not in names]
        # Two different types written (SILVER KNIGHT WAY PL): the first is usually the street's own.
        if len(words) > 2 and words[-1] in types and words[-2] in types:
            without = " ".join(words[:-1])
            if without in self._all_cores:
                names.insert(0, f"{without}{dirs}")
        return names

    def _spellings(self, loc: ParsedLocation):
        if loc.kind == "address" and loc.number is not None:
            for number in swapped_digits(loc.number):  # 4021 EAST PLAZA DR for 4201
                yield replace(loc, number=number), f"#{number}"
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
                return Result(best[3], best[4], "exact", f"{source} address", self._map_name(key, number, best))
        return None

    def _map_name(self, key: StreetKey, number: int, at: tuple) -> str | None:
        """OSM's name for what's at this address, if exactly one thing there is named (a plaza with
        several shops at one number gets none) and it's the same spot (within 150 m)."""
        named = [r for r in self._points(key, number, number, "osm")
                 if r[5] and distance_m((r[3], r[4]), (at[3], at[4])) <= 150]
        names = {r[5] for r in named}
        return names.pop() if len(names) == 1 else None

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
