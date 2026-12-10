"""Geocode every location a source has published that the location table doesn't have yet."""

from __future__ import annotations

import logging
from collections import Counter

from place_names import place_name
from resolve import Resolver
from sources import Source
from store import SqlStore
from streets import parse_location

logger = logging.getLogger(__name__)

# Bump when parsing or resolving changes, so every stored location is redone on the next run.
RULES = 2  # 2: UCF place names
# Locations that weren't found are retried after this many days, and right after any reference refresh.
RETRY_DAYS = 14
BATCH = 500


def pending(connection, source: Source, redo: bool) -> list[str]:
    with connection.cursor() as cur:
        cur.execute(
            f"""SELECT DISTINCT r.{source.raw_column}
                FROM {source.raw_table} r
                LEFT JOIN {source.table} l ON l.location = r.{source.raw_column}
                WHERE r.{source.raw_column} IS NOT NULL
                  AND (%s OR l.location IS NULL OR l.rules < %s
                       OR (l.status = 'not_found' AND l.geocoded_at < now() - make_interval(days => %s))
                       -- after a reference refresh, recheck what newer data could improve
                       OR ((l.status = 'not_found' OR l.precision = 'street')
                           AND l.geocoded_at < (SELECT max(loaded_at) FROM ref_loads)))""",
            (redo, RULES, RETRY_DAYS),
        )
        return [row[0] for row in cur.fetchall()]


def run(connection, source: Source, redo: bool = False) -> Counter:
    locations = pending(connection, source, redo)
    resolver = Resolver(SqlStore(connection), source.name, source.bounds, source.anchors, source.street_radius_m)
    tally = Counter()
    rows = []
    for location in locations:
        parsed = parse_location(location)
        result = resolver.resolve(parsed)
        if result:
            status = "located"
        elif parsed.kind == "unmappable":
            status = "unmappable"
        else:
            status = "not_found"
        tally[result.precision if result else status] += 1
        place = result.place if result else None
        if source.place_names and not place:
            place = place_name(location)
        rows.append((
            location, parsed.kind, parsed.number, parsed.number_hi, parsed.street, parsed.cross_street,
            parsed.display(), result.lat if result else None, result.lng if result else None,
            place, result.precision if result else None,
            result.method if result else None, status, RULES,
        ))
        if len(rows) >= BATCH:
            save(connection, source, rows)
            rows = []
    save(connection, source, rows)
    log = logger.info if locations else logger.debug
    log("%s: geocoded %d new or due locations: %s", source.name, len(locations), dict(tally) or "nothing to do")
    return tally


def save(connection, source: Source, rows: list[tuple]) -> None:
    if not rows:
        return
    with connection.transaction(), connection.cursor() as cur:
        cur.executemany(
            f"""INSERT INTO {source.table}
                    (location, kind, number, number_hi, street, cross_street, display, lat, lng, place,
                     precision, method, status, rules, geocoded_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (location) DO UPDATE SET
                    kind = EXCLUDED.kind, number = EXCLUDED.number, number_hi = EXCLUDED.number_hi,
                    street = EXCLUDED.street, cross_street = EXCLUDED.cross_street, display = EXCLUDED.display,
                    lat = EXCLUDED.lat, lng = EXCLUDED.lng, place = EXCLUDED.place, precision = EXCLUDED.precision,
                    method = EXCLUDED.method, status = EXCLUDED.status, rules = EXCLUDED.rules,
                    geocoded_at = EXCLUDED.geocoded_at""",
            rows,
        )
