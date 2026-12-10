"""Geocode UCF, Orlando PD and OCSO locations from local reference data.

  uv run src setup                         create the tables, starting places and street aliases, views and triggers
  uv run src reference [county|tiger|osm|all]   (re)load reference data
  uv run src geocode [ucf|orlando|orange|all] [--redo]
  uv run src listen                        run as a service: geocode as soon as rows arrive
"""

import argparse
import logging
import sys
from configparser import ConfigParser
from pathlib import Path

import psycopg

import geocode
import listen
from logging_setup import setup_logging
from reference import county, osm, tiger
from sources import SOURCES

logger = logging.getLogger("geocoder")

ROOT = Path(__file__).resolve().parent.parent
REFERENCE = {"county": county, "tiger": tiger, "osm": osm}


def connect(config_path: Path) -> psycopg.Connection:
    config = ConfigParser(interpolation=None)
    with config_path.open(encoding="utf-8") as f:
        config.read_file(f)
    s = config["postgresql"] if config.has_section("postgresql") else config["POSTGRESQL"]
    return psycopg.connect(
        host=s["host"], port=s.getint("port", fallback=5432), dbname=s["database"],
        user=s["user"], password=s.get("password", ""), connect_timeout=15, autocommit=True,
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=Path("config.ini"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("setup", help="create the tables, starting places, views and triggers")
    ref = sub.add_parser("reference", help="load reference data")
    ref.add_argument("which", nargs="?", default="all", choices=(*REFERENCE, "all"))
    geo = sub.add_parser("geocode", help="geocode new or due locations")
    geo.add_argument("source", nargs="?", default="all", choices=(*SOURCES, "all"))
    geo.add_argument("--redo", action="store_true", help="redo every location, not just new or due ones")
    sub.add_parser("listen", help="run as a service, geocoding when the triggers report new rows")
    options = parser.parse_args(argv)
    setup_logging()

    if options.command == "listen":
        def handle(conn, name):
            if name == "places":  # the places table changed
                for source in SOURCES.values():
                    geocode.recheck_places(conn, source)
            elif name == "aliases":  # the street_aliases table changed
                for source in SOURCES.values():
                    geocode.recheck_aliases(conn, source)
            else:
                geocode.run(conn, SOURCES[name])
        listen.serve(lambda: connect(options.config), handle, (*SOURCES, "places", "aliases"))
        return 0

    try:
        with connect(options.config) as connection:
            if options.command == "setup":
                for name in ("schema.sql", "places.sql", "street_aliases.sql", "views.sql", "triggers.sql"):
                    connection.execute((ROOT / "sql" / name).read_text())
                logger.info("Tables, places, views and triggers are set up")
            elif options.command == "reference":
                for name in REFERENCE if options.which == "all" else (options.which,):
                    REFERENCE[name].load(connection)
            else:
                for name in SOURCES if options.source == "all" else (options.source,):
                    geocode.run(connection, SOURCES[name], redo=options.redo)
    except (OSError, ValueError, KeyError, psycopg.Error) as error:
        logger.error("%s failed: %s: %s", options.command, type(error).__name__, error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
