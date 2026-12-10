"""Run as a service: geocode a source as soon as its table gets new or changed locations.

Triggers on the raw tables send NOTIFY geocode, '<source>' (see sql/triggers.sql). Notifications sent
while the service is down are lost, so it also checks every source on startup and every SWEEP_SECONDS.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

import psycopg

logger = logging.getLogger(__name__)

CHANNEL = "geocode"
GATHER_SECONDS = 5     # after a notification, wait this long for more before geocoding
SWEEP_SECONDS = 600    # check every source this often anyway
RECONNECT_SECONDS = 30


def serve(
    connect: Callable[[], psycopg.Connection],
    run_source: Callable[[psycopg.Connection, str], object],
    sources: tuple[str, ...],
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    rounds: int | None = None,
) -> None:
    """Listen forever (or for ``rounds`` wait periods, for tests), reconnecting after database errors."""
    while rounds is None or rounds > 0:
        try:
            with connect() as connection:
                connection.execute(f"LISTEN {CHANNEL}")
                logger.info("Listening for new locations from %s", ", ".join(sources))
                last_sweep = None
                while rounds is None or rounds > 0:
                    if last_sweep is None or clock() - last_sweep >= SWEEP_SECONDS:
                        for source in sources:
                            run_source(connection, source)
                        last_sweep = clock()
                    due = set()
                    for note in connection.notifies(timeout=GATHER_SECONDS):
                        if note.payload in sources:
                            due.add(note.payload)
                        else:
                            logger.warning("Ignoring notification for unknown source %r", note.payload)
                    for source in sorted(due):
                        run_source(connection, source)
                    if rounds is not None:
                        rounds -= 1
        except psycopg.OperationalError as error:
            logger.error("Database connection lost (%s); reconnecting in %ds", error, RECONNECT_SECONDS)
            if rounds is not None:
                rounds -= 1
            sleep(RECONNECT_SECONDS)
