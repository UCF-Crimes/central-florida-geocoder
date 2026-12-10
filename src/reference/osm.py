"""OpenStreetMap addresses and named streets for the area, from the Overpass API.

Streets that cross share an OSM node, which gives exact intersections. One request per refresh.
"""

from __future__ import annotations

import logging

from reference.common import AREA, fetch_json, replace_source
from streets import street_key

logger = logging.getLogger(__name__)

SERVERS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter")


def query() -> str:
    s, w, n, e = AREA
    box = f"{s},{w},{n},{e}"
    return f"""[out:json][timeout:600][maxsize:1073741824];
(nwr["addr:housenumber"]["addr:street"]({box}););
out tags center;
way["highway"]["name"]({box});
out tags geom;
way["highway"]["name"]({box});
out skel;"""


def download() -> dict:
    error = None
    for server in SERVERS:
        try:
            return fetch_json(server, {"data": query()}, timeout=900)
        except (OSError, ValueError) as e:
            logger.warning("Overpass server %s failed: %s", server, e)
            error = e
    raise OSError(f"Every Overpass server failed: {error}")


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
    points, segments, nodes = build(download())
    replace_source(connection, "osm", points, segments, nodes, note="Overpass API")
