"""Normalize street names and parse each source's location text.

Every data set writes the same street differently: the UCF log says ``601 LIVINGSTON ST W``,
the county ``601 W Livingston St`` and OpenStreetMap ``601 West Livingston Street``. They all
reduce to the same key here: the core name with standard abbreviations, plus the set of
directions, so a direction written before or after the name still matches.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

DIRECTIONS = {
    "N": "N", "S": "S", "E": "E", "W": "W", "NE": "NE", "NW": "NW", "SE": "SE", "SW": "SW",
    "NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W",
    "NORTHEAST": "NE", "NORTHWEST": "NW", "SOUTHEAST": "SE", "SOUTHWEST": "SW",
}
STREET_TYPES = {
    "STREET": "ST", "ST": "ST", "DRIVE": "DR", "DR": "DR", "ROAD": "RD", "RD": "RD",
    "AVENUE": "AVE", "AVE": "AVE", "AV": "AVE", "BOULEVARD": "BLVD", "BLVD": "BLVD", "BLD": "BLVD",
    "BL": "BLVD", "BLV": "BLVD", "BV": "BLVD", "LANE": "LN", "LN": "LN", "COURT": "CT", "CT": "CT", "CIRCLE": "CIR", "CIR": "CIR",
    "PLACE": "PL", "PL": "PL", "PARKWAY": "PKWY", "PKWY": "PKWY", "TRAIL": "TRL", "TRL": "TRL", "TR": "TRL",
    "TERRACE": "TER", "TER": "TER", "HIGHWAY": "HWY", "HWY": "HWY", "LOOP": "LOOP", "WAY": "WAY",
    "SQUARE": "SQ", "SQ": "SQ", "POINT": "PT", "PT": "PT", "COVE": "CV", "CV": "CV",
    "CROSSING": "XING", "XING": "XING", "RUN": "RUN", "ROW": "ROW", "PLAZA": "PLZ", "PLZ": "PLZ",
    "PATH": "PATH", "PIKE": "PIKE", "ALLEY": "ALY", "ALY": "ALY", "EXPRESSWAY": "EXPY", "EXPY": "EXPY",
    "TURNPIKE": "TPKE", "TPKE": "TPKE", "BEND": "BND", "BND": "BND", "PASS": "PASS", "WALK": "WALK",
}
# Words the UCF log abbreviates that the map data spells out.
WORDS = {"FL": "FLORIDA", "MT": "MOUNT", "FT": "FORT"}
ORDINALS = {
    "FIRST": "1ST", "SECOND": "2ND", "THIRD": "3RD", "FOURTH": "4TH", "FIFTH": "5TH",
    "SIXTH": "6TH", "SEVENTH": "7TH", "EIGHTH": "8TH", "NINTH": "9TH", "TENTH": "10TH",
}
# Highways known by a number and a name. Both sides are reduced to the route.
ROUTE_ALIASES = {
    "EAST WEST EXPY": "SR 408", "EAST-WEST EXPY": "SR 408", "SPESSARD L HOLLAND EAST WEST EXPY": "SR 408",
    "ORANGE BLOSSOM TRL": "US 441", "SEMORAN BLVD": "SR 436", "INTERSTATE 4": "I 4",
    "BEACHLINE EXPY": "SR 528", "BEE LINE EXPY": "SR 528", "CENTRAL FLORIDA GREENEWAY": "SR 417",
    "GREENEWAY": "SR 417", "DANIEL WEBSTER WESTERN BELTWAY": "SR 429", "WESTERN BELTWAY": "SR 429",
}
_ROUTE = re.compile(r"^(SR|US|CR|I|STATE ROAD|STATE RD|COUNTY ROAD|COUNTY RD|INTERSTATE)[- ]?(\d+)$")
_ROUTE_PREFIX = {"STATE ROAD": "SR", "STATE RD": "SR", "COUNTY ROAD": "CR", "COUNTY RD": "CR", "INTERSTATE": "I"}


@dataclass(frozen=True)
class StreetKey:
    core: str
    dirs: str = ""  # sorted directions joined by spaces, "" for none

    def __str__(self) -> str:
        return f"{self.dirs} {self.core}".strip()


def clean(text: str | None) -> str:
    text = (text or "").upper().replace("\xa0", " ").replace("'", "").replace("\u2019", "")
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 /&\-\[\]]", " ", text)).strip()


def street_key(name: str | None) -> StreetKey:
    """The matching key for a street name in any of our sources."""
    tokens = re.sub(r"[^A-Z0-9 ]", " ", clean(name).replace("-", " ")).split()
    whole = " ".join(ORDINALS.get(t, STREET_TYPES.get(t, t)) for t in tokens)
    if whole in ROUTE_ALIASES:  # before direction stripping: "EAST WEST EXPY" is a name, not East + West Expy
        return StreetKey(ROUTE_ALIASES[whole])
    dirs = set()
    if len(tokens) > 1 and tokens[0] in DIRECTIONS:
        dirs.add(DIRECTIONS[tokens.pop(0)])
    if len(tokens) > 1 and tokens[-1] in DIRECTIONS:
        dirs.add(DIRECTIONS[tokens.pop()])
    # The same street type twice (RESEARCH PKWY PKWY, PARRAMORE AV AVE). Different types in a row
    # are usually part of the name: HOME RUN CT, VISTA COVE LN.
    while len(tokens) > 2 and tokens[-1] in STREET_TYPES and STREET_TYPES.get(tokens[-2]) == STREET_TYPES[tokens[-1]]:
        tokens.pop()
    # A direction just before the street type, as the UCF log sometimes writes it: GEMINI N BLVD.
    # Only one-letter directions: in NONA WEST BLVD or KEY WEST WAY the word is part of the name.
    if len(tokens) > 2 and tokens[-2] in ("N", "S", "E", "W") and tokens[-1] in STREET_TYPES:
        dirs.add(DIRECTIONS[tokens.pop(-2)])
    tokens = [ORDINALS.get(t, STREET_TYPES.get(t, WORDS.get(t, t))) for t in tokens]
    core = " ".join(tokens)
    if route := _ROUTE.match(core):
        core = f"{_ROUTE_PREFIX.get(route[1], route[1])} {route[2]}"
    core = ROUTE_ALIASES.get(core, core)
    return StreetKey(core, " ".join(sorted(dirs)))


@dataclass(frozen=True)
class ParsedLocation:
    """A location broken into parts. ``kind`` is address, block, street, intersection, place or unmappable."""

    kind: str
    number: int | None = None
    number_hi: int | None = None
    street: str | None = None
    cross_street: str | None = None
    text: str = ""

    def display(self) -> str:
        title = lambda s: " ".join(w if re.match(r"^(\d+(ST|ND|RD|TH)|[NSEW]{1,2}|SR|US|CR|I)$", w) else w.title() for w in s.split())
        if self.kind == "address":
            return f"{self.number} {title(self.street)}"
        if self.kind == "block":
            return f"{self.number} block of {title(self.street)}"
        if self.kind == "street":
            return title(self.street)
        if self.kind == "intersection":
            return f"{title(self.street)} & {title(self.cross_street)}"
        return title(self.text)


# Locations that can never be placed: withheld, missing, or too vague.
UNMAPPABLE = {"RESTRICTED ADDRESS", "NOT AVAILABLE", "NONE", "UNKNOWN", "UNK", "PARKING LOT", "DRIVEWAY",
              "[UNK] DRIVEWAY", "[UNK] PARKING LOT", "PRIVATE PROPERTY", "N A", "NA"}
_BARE_BLOCK = re.compile(r"^\d+ ?(?:BLOCK|BLK)$")
_BLOCK = re.compile(r"^(\d+) ?(?:BLOCK|BLK) (.+)$")
_RANGE = re.compile(r"^\[ ?(\d+) ?- ?(\d+) ?\] ?(.+)$")
_UNKNOWN = re.compile(r"^\[ ?UNK ?\] ?(.+)$")
_ADDRESS = re.compile(r"^(\d+)[A-Z]? (.+)$")
_UNIT_FIRST = re.compile(r"^\d{1,4}[A-Z]? (\d{3,6}[A-Z]? .+)$")  # "101 3740 LIBRA DR": unit 101
_SPLIT = re.compile(r"\s*/\s*|\s+AND\s+|\s*&\s*")
# Two streets with only a period between them: CENTRAL FLORDA BLVD. ALAFAYA TRL.
_PERIOD_SPLIT = re.compile(r"^(.+?\b(?:BLVD|BLD|BLV|BV|RD|DR|ST|AVE|AV|TRL|TR|PKWY|LN|CT|CIR|WAY))\.\s+([A-Z].+?)\.?$")
_UNIT = re.compile(r"\s+(?:APT|UNIT|STE|SUITE|BLDG|RM|ROOM|#)\s*\S+$")


def parse_location(text: str | None) -> ParsedLocation:
    """Parse a location from any of the three sources.

      5500 BLOCK ESTABROOK WOODS DR   (Orlando PD)  -> block 5500-5599
      [5401 - 5550] PATRICIA DRIVE    (OCSO)        -> block 5401-5550
      [UNK] HATHERTON CIR             (OCSO)        -> street
      BON AIR DRIVE/SILVER STAR ROAD  (any)         -> intersection
      GEMINI BLVD AND UNIVERSITY BLVD (UCF)         -> intersection
      12101 CHALLENGER PKWY           (UCF)         -> address
      B8 PARKING LOT, GOAA AS1                      -> place
    """
    raw = clean(text)
    upper = (text or "").upper().strip()
    if not _SPLIT.search(raw) and (m := _PERIOD_SPLIT.match(upper)):
        first, second = clean(m[1]), clean(m[2])
        if looks_like_street(first) and looks_like_street(second):
            return ParsedLocation("intersection", street=first, cross_street=second, text=raw)
    if not raw or raw in UNMAPPABLE or _BARE_BLOCK.match(raw):
        return ParsedLocation("unmappable", text=raw)
    if m := _BLOCK.match(raw):
        return ParsedLocation("block", int(m[1]), int(m[1]) + 99, m[2], text=raw)
    if m := _RANGE.match(raw):
        lo, hi = sorted((int(m[1]), int(m[2])))
        return ParsedLocation("block", lo, hi, m[3], text=raw)
    if m := _UNKNOWN.match(raw):
        return _street_or_intersection(m[1], raw)
    address = _UNIT.sub("", raw)
    if (m := _UNIT_FIRST.match(address)) and looks_like_street(m[1].split(" ", 1)[1]):
        address = m[1]
    if m := _ADDRESS.match(address):
        if not _SPLIT.search(m[2]) and (looks_like_street(m[2]) or bare_name(m[2])):
            return ParsedLocation("address", int(m[1]), street=m[2], text=raw)
    return _street_or_intersection(raw, raw)


def _street_or_intersection(part: str, raw: str) -> ParsedLocation:
    parts = [p for p in _SPLIT.split(part) if p]
    if len(parts) >= 2 and all(looks_like_street(p) or bare_name(p) for p in parts[:2]):
        return ParsedLocation("intersection", street=parts[0], cross_street=parts[1], text=raw)
    if len(parts) == 1 and looks_like_street(parts[0]):
        return ParsedLocation("street", street=parts[0], text=raw)
    return ParsedLocation("place", text=raw)


# Words that make a typeless name a place rather than a street: B8 PARKING LOT, MEMORY MALL.
_PLACE_WORDS = {"LOT", "PARKING", "GARAGE", "FIELD", "HALL", "BUILDING", "BLDG", "CENTER", "MALL", "POND",
                "LIBRARY", "ARENA", "STADIUM", "GYM", "UNION", "COMPLEX", "QUAD", "QUADRANGLE", "COURTS",
                "RAMP", "EXIT", "ENTRANCE", "OVERPASS", "BRIDGE", "HOUSE", "APARTMENTS", "STORE", "SCHOOL"}


def bare_name(part: str) -> bool:
    """A street written without its type, e.g. ALAFAYA or KNIGHTS VICTORY. The resolver adds the type."""
    tokens = part.split()
    return 0 < len(tokens) <= 3 and all(t.isalpha() for t in tokens) and not _PLACE_WORDS & set(tokens) \
        and part not in UNMAPPABLE and not all(t in DIRECTIONS for t in tokens)


def looks_like_street(part: str) -> bool:
    tokens = part.split()
    return bool(tokens) and (bool(_ROUTE.match(part)) or any(t in STREET_TYPES for t in tokens[1:]) or street_key(part).core in ROUTE_ALIASES.values())
