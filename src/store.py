"""Read reference data for the resolver: from PostgreSQL in production, from memory in tests."""

from __future__ import annotations

from collections import defaultdict
from functools import lru_cache

from places import Place
from resolve import Segment


class SqlStore:
    """Reference lookups against the ref_* tables, cached for the length of one run."""

    def __init__(self, connection):
        self.connection = connection
        self._places = None
        self.segments = lru_cache(maxsize=4096)(self._segments)
        self.nodes = lru_cache(maxsize=4096)(self._nodes)
        self._street_cores = None

    def places(self):
        if self._places is None:
            with self.connection.cursor() as cur:
                cur.execute("SELECT id, applies_to, pattern, match, name, lat, lng FROM places")
                self._places = [Place(*row) for row in cur.fetchall()]
        return self._places

    def street_aliases(self):
        with self.connection.cursor() as cur:
            cur.execute("SELECT applies_to, written, means FROM street_aliases")
            return cur.fetchall()

    def street_cores(self):
        if self._street_cores is None:
            with self.connection.cursor() as cur:
                cur.execute("SELECT street_core FROM ref_street_segments UNION SELECT street_core FROM ref_address_points")
                self._street_cores = {row[0] for row in cur.fetchall()}
        return self._street_cores

    def points(self, core, lo, hi):
        with self.connection.cursor() as cur:
            cur.execute(
                "SELECT source, street_dirs, number, lat, lng, name FROM ref_address_points"
                " WHERE street_core = %s AND number BETWEEN %s AND %s",
                (core, lo, hi),
            )
            return cur.fetchall()

    def _segments(self, core):
        with self.connection.cursor() as cur:
            cur.execute(
                "SELECT source, street_dirs, number_lo, number_hi, lats, lngs FROM ref_street_segments WHERE street_core = %s",
                (core,),
            )
            return [Segment(s, d, lo, hi, tuple(zip(lats, lngs))) for s, d, lo, hi, lats, lngs in cur.fetchall()]

    def _nodes(self, core):
        with self.connection.cursor() as cur:
            cur.execute("SELECT source, street_dirs, node, lat, lng FROM ref_street_nodes WHERE street_core = %s", (core,))
            return cur.fetchall()


class MemoryStore:
    """The same lookups over plain lists, for tests and offline comparisons."""

    def __init__(self, points=(), segments=(), nodes=(), places=(), aliases=()):
        self._points = defaultdict(list)
        for source, core, dirs, number, lat, lng, *name in points:
            self._points[core].append((source, dirs, number, lat, lng, name[0] if name else None))
        self._segments = defaultdict(list)
        for source, core, seg in segments:
            self._segments[core].append(seg)
        self._nodes = defaultdict(list)
        for source, core, dirs, node, lat, lng in nodes:
            self._nodes[core].append((source, dirs, node, lat, lng))
        self._places = list(places)
        self._aliases = list(aliases)

    def places(self):
        return self._places

    def street_aliases(self):
        return self._aliases

    def street_cores(self):
        return set(self._points) | set(self._segments) | set(self._nodes)

    def points(self, core, lo, hi):
        return [r for r in self._points.get(core, []) if lo <= r[2] <= hi]

    def segments(self, core):
        return list(self._segments.get(core, []))

    def nodes(self, core):
        return list(self._nodes.get(core, []))
