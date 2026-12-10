"""U.S. Census TIGER/Line address ranges (ADDRFEAT) for Orange and the surrounding counties.

The same house-number ranges Nominatim uses for U.S. addresses. They fill the gaps where
OpenStreetMap has streets but no house numbers, and cover the counties around Orange.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from datetime import date

import shapefile

from reference.common import AREA, fetch, node_key, replace_source
from streets import street_key

logger = logging.getLogger(__name__)

COUNTIES = {"12095": "Orange", "12117": "Seminole", "12097": "Osceola", "12069": "Lake", "12009": "Brevard", "12127": "Volusia"}
URL = "https://www2.census.gov/geo/tiger/TIGER{year}/ADDRFEAT/tl_{year}_{fips}_addrfeat.zip"


def house_number(value) -> int | None:
    m = re.match(r"^(\d+)", str(value or "").strip())
    return int(m[1]) if m else None


def download(fips: str) -> bytes:
    for year in (date.today().year, date.today().year - 1):
        try:
            return fetch(URL.format(year=year, fips=fips), timeout=300, attempts=2)
        except OSError:
            logger.info("TIGER %s not available for %s; trying the year before", year, COUNTIES[fips])
    raise OSError(f"No TIGER address ranges found for {COUNTIES[fips]} County")


def build(zips: dict[str, bytes]):
    s, w, n, e = AREA
    segments, nodes = [], []
    for fips, data in zips.items():
        archive = zipfile.ZipFile(io.BytesIO(data))
        stem = next(name[:-4] for name in archive.namelist() if name.endswith(".shp"))
        reader = shapefile.Reader(
            shp=io.BytesIO(archive.read(stem + ".shp")), dbf=io.BytesIO(archive.read(stem + ".dbf")), shx=io.BytesIO(archive.read(stem + ".shx"))
        )
        fields = [f[0] for f in reader.fields[1:]]
        for record, shape in zip(reader.iterRecords(), reader.iterShapes()):
            a = dict(zip(fields, record))
            name = a.get("FULLNAME")
            sides = [(house_number(a.get(f"{side}FROMHN")), house_number(a.get(f"{side}TOHN"))) for side in ("L", "R")]
            sides = [(lo, hi) for lo, hi in sides if lo is not None and hi is not None]
            coords = [(y, x) for x, y in shape.points]
            if not name or not sides or not coords or not any(s <= lat <= n and w <= lng <= e for lat, lng in coords):
                continue
            # Numbers run FROM -> TO along the line's direction; flip the line if they fall.
            start, end = sides[0]
            if start > end:
                coords = coords[::-1]
            numbers = [x for pair in sides for x in pair]
            key = street_key(name)
            segments.append((key.core, key.dirs, min(numbers), max(numbers), [c[0] for c in coords], [c[1] for c in coords]))
            for lat, lng in (coords[0], coords[-1]):
                nodes.append((key.core, key.dirs, node_key(lat, lng), lat, lng))
    return segments, nodes


def load(connection) -> None:
    zips = {fips: download(fips) for fips in COUNTIES}
    segments, nodes = build(zips)
    replace_source(connection, "tiger", (), segments, nodes, note="counties: " + ", ".join(COUNTIES.values()))
