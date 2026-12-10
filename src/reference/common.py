"""Shared helpers for loading reference data."""

from __future__ import annotations

import json
import logging
import time
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)

# Orange County plus about 25 km on every side (Seminole, Osceola, Lake, Brevard, south Volusia).
AREA = (28.08, -81.91, 29.05, -80.61)  # south, west, north, east
USER_AGENT = "central-florida-geocoder/1.0 (+https://github.com/UCF-Crimes/central-florida-geocoder)"


def fetch(url: str, data: dict | None = None, timeout: int = 300, attempts: int = 4) -> bytes:
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    request = urllib.request.Request(url, data=body, headers={"User-Agent": USER_AGENT})
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except OSError as error:
            if attempt == attempts:
                raise
            logger.warning("Fetching %s failed (%s); retrying", url.split("?")[0], error)
            time.sleep(10 * attempt)
    raise AssertionError("unreachable")


def fetch_json(url: str, data: dict | None = None, timeout: int = 300) -> dict:
    return json.loads(fetch(url, data, timeout))


def node_key(lat: float, lng: float) -> str:
    """A street-end node shared by every segment that ends within ~10 m of this point."""
    return f"c{lat:.4f},{lng:.4f}"


def replace_source(connection, source: str, points=(), segments=(), nodes=(), note: str = "") -> None:
    """Swap one source's reference rows in a single transaction."""
    with connection.transaction(), connection.cursor() as cur:
        for table in ("ref_address_points", "ref_street_segments", "ref_street_nodes"):
            cur.execute(f"DELETE FROM {table} WHERE source = %s", (source,))
        with cur.copy("COPY ref_address_points (source, number, street_core, street_dirs, lat, lng, name) FROM STDIN") as copy:
            for row in points:  # (number, core, dirs, lat, lng[, name])
                copy.write_row((source, *row, *([None] * (6 - len(row)))))
        with cur.copy("COPY ref_street_segments (source, street_core, street_dirs, number_lo, number_hi, lats, lngs) FROM STDIN") as copy:
            for row in segments:
                copy.write_row((source, *row))
        with cur.copy("COPY ref_street_nodes (source, street_core, street_dirs, node, lat, lng) FROM STDIN") as copy:
            for row in nodes:
                copy.write_row((source, *row))
        counts = []
        for table in ("ref_address_points", "ref_street_segments", "ref_street_nodes"):
            cur.execute(f"SELECT count(*) FROM {table} WHERE source = %s", (source,))
            counts.append(cur.fetchone()[0])
        cur.execute(
            "INSERT INTO ref_loads (source, loaded_at, rows, note) VALUES (%s, now(), %s, %s)"
            " ON CONFLICT (source) DO UPDATE SET loaded_at = now(), rows = EXCLUDED.rows, note = EXCLUDED.note",
            (source, sum(counts), note),
        )
    logger.info("Loaded %s: %d address points, %d street segments, %d street nodes", source, *counts)
