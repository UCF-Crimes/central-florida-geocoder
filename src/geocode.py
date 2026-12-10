"""Geocode every location a source has published that the location table doesn't have yet."""

from __future__ import annotations

import logging
from collections import Counter

from places import matching
from resolve import Resolver
from sources import Source
from store import SqlStore
from streets import parse_location

logger = logging.getLogger(__name__)

# Bump when parsing or resolving changes, so every stored location is redone on the next run.
RULES = 5  # 2: places table; 3: hand-typed UCF addresses; 4: street aliases, more UCF spellings; 5: map names, number swaps
# Locations that weren't found are retried after this many days, and right after any reference refresh.
RETRY_DAYS = 14
BATCH = 500


def make_resolver(connection, source: Source) -> Resolver:
    return Resolver(SqlStore(connection), source.name, source.bounds, source.anchors, source.street_radius_m,
                    source.near_m, source.near_anchors)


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


def run(connection, source: Source, redo: bool = False, locations: list[str] | None = None) -> Counter:
    """Geocode the source's new or due locations (or just `locations`) and store them."""
    if locations is None:
        locations = pending(connection, source, redo)
    resolver = make_resolver(connection, source)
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
        _, named = matching(resolver.places, parsed.text)
        rows.append((
            location, parsed.kind, parsed.number, parsed.number_hi, parsed.street, parsed.cross_street,
            parsed.display(), result.lat if result else None, result.lng if result else None,
            named.id if named else None, result.precision if result else None,
            result.method if result else None, status, RULES, result.name if result else None,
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
                    (location, kind, number, number_hi, street, cross_street, display, lat, lng, place_id,
                     precision, method, status, rules, map_name, geocoded_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (location) DO UPDATE SET
                    kind = EXCLUDED.kind, number = EXCLUDED.number, number_hi = EXCLUDED.number_hi,
                    street = EXCLUDED.street, cross_street = EXCLUDED.cross_street, display = EXCLUDED.display,
                    lat = EXCLUDED.lat, lng = EXCLUDED.lng, place_id = EXCLUDED.place_id, precision = EXCLUDED.precision,
                    method = EXCLUDED.method, status = EXCLUDED.status, rules = EXCLUDED.rules,
                    map_name = EXCLUDED.map_name, geocoded_at = EXCLUDED.geocoded_at""",
            rows,
        )


def recheck_places(connection, source: Source) -> tuple[int, int]:
    """After the places table changes: relink names, and redo locations whose coordinates came
    from a place, or now should. Returns (relinked, redone)."""
    resolver = make_resolver(connection, source)
    with connection.cursor() as cur:
        cur.execute(f"SELECT location, place_id, method FROM {source.table}")
        rows = cur.fetchall()
    relink, redo = [], []
    for location, place_id, method in rows:
        located, named = matching(resolver.places, parse_location(location).text)
        if (f"place {located.id}" if located else None) != (method if (method or "").startswith("place ") else None):
            redo.append(location)
        elif (named.id if named else None) != place_id:
            relink.append((named.id if named else None, location))
    if relink:
        with connection.transaction(), connection.cursor() as cur:
            cur.executemany(f"UPDATE {source.table} SET place_id = %s WHERE location = %s", relink)
    if redo:
        run(connection, source, locations=redo)
    if relink or redo:
        logger.info("%s: places changed: %d names relinked, %d locations redone", source.name, len(relink), len(redo))
    return len(relink), len(redo)


def recheck_aliases(connection, source: Source) -> int:
    """After street_aliases changes: redo locations that use an aliased name, or did before."""
    resolver = make_resolver(connection, source)
    with connection.cursor() as cur:
        cur.execute(f"SELECT location, method FROM {source.table}")
        rows = cur.fetchall()
    redo = []
    for location, method in rows:
        parsed = parse_location(location)
        if resolver.with_aliases(parsed) != parsed or "alias" in (method or ""):
            redo.append(location)
    if redo:
        run(connection, source, locations=redo)
        logger.info("%s: street aliases changed: %d locations redone", source.name, len(redo))
    return len(redo)
