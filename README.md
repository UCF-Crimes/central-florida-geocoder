# central-florida-geocoder

Places incident locations from Central Florida police and campus sources on the map, using reference data
stored in our own database instead of an online geocoder. It currently handles the UCF Police daily crime log,
Orlando PD and Orange County Sheriff's Office (OCSO) active calls; another source is a parser and an entry in
`src/sources.py`.

Importers store each location exactly as the source published it (`5500 BLOCK ESTABROOK WOODS DR`,
`[5401 - 5550] PATRICIA DRIVE`, `GEMINI BLVD AND UNIVERSITY BLVD`). This job parses each new location and
writes one row per distinct location to `ucf_locations`, `orlando_locations` or `orange_locations`, with its
coordinates, how precise they are and which method found them. Readers join their records to these tables.

## Reference data

| Source | What it gives | Area |
|---|---|---|
| [Orange County GIS](https://ocgis4.ocfl.net/arcgis/rest/services/AGOL_Open_Data/MapServer) | every official address point; street segments with house-number ranges | Orange County, including Orlando |
| [OpenStreetMap](https://www.openstreetmap.org) (Overpass API) | addresses, named streets, shared nodes where streets cross | Orange County plus ~25 km on every side |
| [Census TIGER/Line](https://www.census.gov/geographies/mapping-files/time-series/geo/tiger-line-file.html) address ranges | house-number ranges for streets OSM has no numbers for | Orange, Seminole, Osceola, Lake, Brevard, Volusia |
| `known_places` | our own list: campus lots and buildings, landmarks, corrections | anywhere |

## Where the reference data comes from, and keeping it current

Geocoding never calls an online service: each lookup reads only the `ref_*` tables in our database.
Those tables are filled by `uv run src reference`, which downloads each source in bulk:

| Source | Downloaded from | How | Changes | Suggested refresh |
|---|---|---|---|---|
| County GIS | Orange County's ArcGIS map service | its query API, paged (~1,100 requests, ~3 min) | new subdivisions and readdressing | monthly |
| OpenStreetMap | Overpass API | one request for the whole area | constant small edits | monthly |
| TIGER/Line | census.gov | six zip files, one per county | once a year | yearly (monthly is harmless) |

Nothing refreshes by itself: schedule `uv run src reference all` (for example a monthly systemd timer).

A refresh replaces one source's rows in a single transaction, so a failed or partial download leaves the
previous data in place and geocoding carries on with it. `ref_loads` records when each source was last
loaded and how many rows it has.

After a refresh, the next `geocode` run rechecks every location that wasn't found or was only placed at
street level, since the new data may place it better. Locations already placed at an address, block or
intersection are kept; run `geocode --redo` to redo everything.

## How a location is placed

1. **Known place**, e.g. `B8 PARKING LOT`.
2. **Address point**: the exact address, or for a block the middle address on that block. County first, then OSM.
3. **House-number range** on a street segment, interpolated along the street. County first, then TIGER.
4. **Intersection**: a point both streets share, else where they pass within 30 m.
5. **The street itself**, when that's all the location says (`[UNK] HATHERTON CIR`).

Street names are compared by a normalized key, so `601 LIVINGSTON ST W`, `601 W Livingston St` and
`601 West Livingston Street` match, and `SR 436` matches `Semoran Blvd`. A street written without a
direction matches every direction of that name; one written with a direction doesn't match the opposite one.

Every result is checked against the source's area and rejected if it falls outside. For UCF, where several
streets share a name the one nearest a campus wins, and a street-only guess more than 3 km from every campus
is dropped.

Locations that can never be placed (`Restricted Address`, `NOT AVAILABLE`, a bare `1 BLOCK`) are marked
`unmappable`. Locations not found are retried after 14 days. Changing the rules means bumping `RULES` in
`src/geocode.py`, and every location is redone on the next run.

## Coverage

Measured over every location in the database in December 2026:

| Source | Records | Unmappable | Placed (of the rest) | Most common precision |
|---|---|---|---|---|
| Orlando PD | 608,693 | 7.1% | 99.0% | block (72%), intersection (19%) |
| OCSO | 347,590 | 0.2% | 98.2% | block (45%), street (36%), intersection (16%) |
| UCF | 2,877 | 0% | 90.2% | exact address (65%), intersection (11%) |

For UCF, county points are a median 26 m from the coordinates the monorepo stored with Google.
Most of the UCF locations still not placed are campus lots and buildings for `known_places`.

## When it runs

Geocoding is triggered by the database, not by a schedule. `setup` adds statement-level triggers to the raw
tables (`crimes`, `orlando_crimes`, `orange_crimes`): whenever rows are inserted, or a row's location
changes, the trigger sends `NOTIFY geocode, '<source>'`. The trigger does nothing else, so imports stay fast
and can't fail because of it.

`uv run src listen` runs as a service, waits for those notifications and geocodes that source's new
locations, usually within a few seconds of the rows being saved. It doesn't matter which program wrote them.
Notifications sent while the service is down are lost, so it also checks every source when it starts and
every 10 minutes, and it reconnects on its own if the database restarts.

For the UCF crime log this means a case loaded at 00:05 has its coordinates well before the 00:10 post.

## Running it

```sh
cp config.example.ini config.ini     # database connection
uv sync
uv run src setup                     # tables, starting known places and triggers (needs the raw tables' owner)
uv run src reference all             # county (~3 min), TIGER, OSM
uv run src listen                    # the service; or `geocode [ucf|orlando|orange|all]` for a one-off run
uv run pytest
```

Schedule `reference all` monthly (see above). Logs go to stderr, at journal priorities under systemd.
