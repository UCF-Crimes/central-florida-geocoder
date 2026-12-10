"""Orange County GIS: every official address point, and street segments with house-number ranges.

Published at https://ocgis4.ocfl.net/arcgis/rest/services/AGOL_Open_Data/MapServer
(layer 0: Address Points, layer 1: Address Range). Covers all of Orange County, including Orlando.
"""

from __future__ import annotations

import logging
from collections import defaultdict

from reference.common import fetch_json, node_key, replace_source
from resolve import distance_m
from streets import street_key

logger = logging.getLogger(__name__)

SERVICE = "https://ocgis4.ocfl.net/arcgis/rest/services/AGOL_Open_Data/MapServer"
NAME_FIELDS = ("PRE_DIRECTION", "PRE_TYPE", "BASENAME", "POST_TYPE", "POST_DIRECTION")
RANGE_FIELDS = ("LEFT_ACTUAL_MIN", "LEFT_ACTUAL_MAX", "RIGHT_ACTUAL_MIN", "RIGHT_ACTUAL_MAX")
THEORETICAL_FIELDS = ("LEFT_THEORETICAL_MIN", "LEFT_THEORETICAL_MAX", "RIGHT_THEORETICAL_MIN", "RIGHT_THEORETICAL_MAX")
PAGE = 1000


def download(layer: int, fields: tuple[str, ...]) -> list[dict]:
    url = f"{SERVICE}/{layer}/query"
    ids = sorted(fetch_json(url, {"where": "1=1", "returnIdsOnly": "true", "f": "json"})["objectIds"])
    logger.info("County layer %d: %d features to download", layer, len(ids))
    features = []
    for i in range(0, len(ids), PAGE):
        chunk = ids[i:i + PAGE]
        page = fetch_json(url, {"objectIds": ",".join(map(str, chunk)), "outFields": ",".join(fields), "outSR": 4326, "f": "json"})
        features += page["features"]
    return features


def street_name(attributes: dict) -> str:
    return " ".join(str(attributes[f]) for f in NAME_FIELDS if attributes.get(f))


def build(points_raw: list[dict], segments_raw: list[dict]):
    points = []
    by_street = defaultdict(list)  # core -> [(number, lat, lng)] for orienting segments
    for f in points_raw:
        a, g = f["attributes"], f.get("geometry")
        number = a.get("ADDRESS_NUMBER")
        if not g or not isinstance(number, int) or number <= 0:
            continue
        key = street_key(street_name(a))
        points.append((number, key.core, key.dirs, g["y"], g["x"]))
        by_street[key.core].append((number, g["y"], g["x"]))

    segments, nodes = [], []
    for f in segments_raw:
        a, g = f["attributes"], f.get("geometry")
        if not g or not g.get("paths"):
            continue
        key = street_key(street_name(a))
        numbers = [a[k] for k in RANGE_FIELDS if a.get(k)] or [a[k] for k in THEORETICAL_FIELDS if a.get(k)]
        lo, hi = (min(numbers), max(numbers)) if numbers else (None, None)
        for path in g["paths"]:
            coords = [(y, x) for x, y in path]
            if lo is not None:
                coords = orient(coords, lo, hi, by_street.get(key.core, ()))
            segments.append((key.core, key.dirs, lo, hi, [c[0] for c in coords], [c[1] for c in coords]))
            for lat, lng in (coords[0], coords[-1]):
                nodes.append((key.core, key.dirs, node_key(lat, lng), lat, lng))
    return points, segments, nodes


def orient(coords, lo, hi, street_points):
    """The county's ranges don't say which end is low: decide from the street's address points."""
    inside = [p for p in street_points if lo <= p[0] <= hi]
    if len(inside) < 2:
        return coords
    low, high = min(inside), max(inside)
    keep = distance_m(coords[0], low[1:]) + distance_m(coords[-1], high[1:])
    flip = distance_m(coords[-1], low[1:]) + distance_m(coords[0], high[1:])
    return coords[::-1] if flip < keep else coords


def load(connection) -> None:
    points_raw = download(0, ("ADDRESS_NUMBER", *NAME_FIELDS))
    segments_raw = download(1, (*NAME_FIELDS, *RANGE_FIELDS, *THEORETICAL_FIELDS))
    points, segments, nodes = build(points_raw, segments_raw)
    replace_source(connection, "county", points, segments, nodes, note=SERVICE)
