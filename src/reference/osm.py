"""OpenStreetMap addresses (with what's there, when named) and named streets for the area.

From Geofabrik's daily Florida extract: one file download, read locally, so there are no query
servers to time out or rate-limit us. Streets that cross share an OSM node, which gives exact
intersections.
"""

from __future__ import annotations

import logging
import os
import shutil
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import osmium

from reference.common import AREA, USER_AGENT, replace_source
from streets import street_key

logger = logging.getLogger(__name__)

EXTRACT = "https://download.geofabrik.de/north-america/us/florida-latest.osm.pbf"
CACHE = Path(os.environ.get("GEOCODER_CACHE", Path.home() / ".cache" / "central-florida-geocoder"))
MAX_AGE = 20 * 3600  # reuse a download newer than this


def download() -> Path:
    """The Florida extract, downloaded unless the cached copy is recent."""
    path = CACHE / "florida-latest.osm.pbf"
    if path.exists() and time.time() - path.stat().st_mtime < MAX_AGE:
        return path
    CACHE.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    request = urllib.request.Request(EXTRACT, headers={"User-Agent": USER_AGENT})
    logger.info("Downloading %s", EXTRACT)
    with urllib.request.urlopen(request, timeout=600) as response, partial.open("wb") as out:
        shutil.copyfileobj(response, out, 1 << 20)
    partial.replace(path)
    logger.info("Downloaded %.0f MB", path.stat().st_size / 1e6)
    return path


def extract_date(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d")


def _inside(lat: float, lng: float) -> bool:
    s, w, n, e = AREA
    return s <= lat <= n and w <= lng <= e


class _Reader(osmium.SimpleHandler):
    """Collects, in the shape the Overpass API returned, what build() needs inside AREA."""

    def __init__(self):
        super().__init__()
        self.elements = []

    def node(self, n):
        t = n.tags
        if "addr:housenumber" in t and "addr:street" in t and n.location.valid() and _inside(n.location.lat, n.location.lon):
            self.elements.append({"type": "node", "lat": n.location.lat, "lon": n.location.lon, "tags": dict(t)})

    def way(self, w):
        t = w.tags
        address = "addr:housenumber" in t and "addr:street" in t and "highway" not in t
        street = "highway" in t and "name" in t
        if not (address or street):
            return
        try:
            nodes = [(nd.ref, nd.lat, nd.lon) for nd in w.nodes if nd.location.valid()]
        except osmium.InvalidLocationError:
            return
        if not nodes or not any(_inside(lat, lng) for _, lat, lng in nodes):
            return
        tags = dict(t)
        if address:
            center = {"lat": sum(n[1] for n in nodes) / len(nodes), "lon": sum(n[2] for n in nodes) / len(nodes)}
            self.elements.append({"type": "way", "id": w.id, "center": center, "tags": tags})
        if street:
            self.elements.append({"type": "way", "id": w.id, "tags": tags,
                                  "geometry": [{"lat": lat, "lon": lng} for _, lat, lng in nodes]})
            self.elements.append({"type": "way", "id": w.id, "nodes": [ref for ref, _, _ in nodes]})


def read(path: Path) -> dict:
    reader = _Reader()
    # locations for ways' nodes, kept only for nodes that exist (Florida: ~1.5 GB of memory)
    reader.apply_file(str(path), locations=True, idx="sparse_mem_array")
    logger.info("Read %d OSM elements inside the area", len(reader.elements))
    return {"elements": reader.elements}


def place_name(tags: dict) -> str | None:
    """What's at an address, if OSM names it: a business, hall or complex, not just the building's address."""
    name = (tags.get("name") or "").strip()
    if not name or name.split()[0].isdigit() or name.upper() == tags.get("addr:street", "").upper():
        return None  # "4294 North Alafaya Trail" is an address, not a name
    return name


def build(data: dict):
    points, geometry, way_nodes = [], {}, {}
    for el in data["elements"]:
        tags = el.get("tags", {})
        if "addr:housenumber" in tags and "addr:street" in tags and "highway" not in tags:
            number = tags["addr:housenumber"].split(";")[0].strip()
            lat = el.get("lat", el.get("center", {}).get("lat"))
            lng = el.get("lon", el.get("center", {}).get("lon"))
            if number.isdigit() and lat is not None:
                key = street_key(tags["addr:street"])
                points.append((int(number), key.core, key.dirs, lat, lng, place_name(tags)))
        if el["type"] == "way" and "geometry" in el:
            names = [tags["name"]] + [tags[k] for k in ("alt_name", "official_name", "old_name", "ref") if k in tags]
            geometry[el["id"]] = (names, el["geometry"])
        elif el["type"] == "way" and "nodes" in el:
            way_nodes[el["id"]] = el["nodes"]

    segments, nodes = [], []
    for way_id, (names, coords) in geometry.items():
        ids = way_nodes.get(way_id)
        if not ids or len(ids) != len(coords):
            continue
        lats, lngs = [c["lat"] for c in coords], [c["lon"] for c in coords]
        for name in {n.strip() for raw in names for n in raw.split(";") if n.strip()}:
            key = street_key(name)
            segments.append((key.core, key.dirs, None, None, lats, lngs))
            nodes += [(key.core, key.dirs, f"o{i}", lat, lng) for i, lat, lng in zip(ids, lats, lngs)]
    return points, segments, nodes


def load(connection) -> None:
    path = download()
    points, segments, nodes = build(read(path))
    replace_source(connection, "osm", points, segments, nodes, note=f"Geofabrik Florida extract, {extract_date(path)}")
