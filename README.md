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
| [OpenStreetMap](https://www.openstreetmap.org) (Geofabrik Florida extract) | addresses and what's named there, named streets, shared nodes where streets cross | Orange County plus ~25 km on every side |
| [Census TIGER/Line](https://www.census.gov/geographies/mapping-files/time-series/geo/tiger-line-file.html) address ranges | house-number ranges for streets OSM has no numbers for | Orange, Seminole, Osceola, Lake, Brevard, Volusia |
| `places` | our own list: campus lots and buildings, landmarks, corrections (see below) | anywhere |

## Where the reference data comes from, and keeping it current

Geocoding never calls an online service: each lookup reads only the `ref_*` tables in our database.
Those tables are filled by `uv run src reference`, which downloads each source in bulk:

| Source | Downloaded from | How | Changes | Suggested refresh |
|---|---|---|---|---|
| County GIS | Orange County's ArcGIS map service | its query API, paged (~1,100 requests, ~3 min) | new subdivisions and readdressing | monthly |
| OpenStreetMap | Geofabrik's daily Florida extract (~660 MB, read locally) | one file download | constant small edits | monthly |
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

UCF PD types its addresses by hand, so the parser also reads a direction before the street type
(`GEMINI N BLVD`), the same type twice (`RESEARCH PKWY PKWY`), a unit number in front (`101 3740 LIBRA DR`),
apostrophes (`KING'S`), `FL` for Florida, `TR` for Trail, `BV`/`BLV` for Boulevard, and two streets with only
a period between them (`CENTRAL FLORDA BLVD. ALAFAYA TRL.`). A street written without a type (`ALAFAYA / CENTAURUS`) is only
placed where the two streets actually cross, never at some street of that name.

For UCF, a location that isn't found, lands more than 5 km from every campus, or is less precise than the
text asks for (an intersection placed only on one of its streets), is tried again with near-miss street
names from the map data and `street_aliases`:

- one typo (`MESA LN` → Mensa Ln, `UNIVERISTY` → University), letters swapped (`PIXYS` → Pyxis,
  `GENIMI` → Gemini) or a missing silent K (`BLACK NIGHT` → Black Knight)
- another street type (`MENSA BLVD` → Mensa Ln), or the type added (`PEGASUS` → Pegasus Dr), also for a
  single long name (`GENINI` → Gemini Blvd)
- joined words (`HOMERUN CT` → Home Run Ct), no direction, or a direction spelled out before the type
  (`GEMINI NORTH BLVD` → Gemini Blvd N), or two different types (`SILVER KNIGHT WAY PL` → Silver Knight Way)
- a bare name with no type, which would otherwise count as a place (`LIBRA S` → Libra Dr)

A corrected result is used only if it lands within 5 km of an **Orlando-area** campus (Main, Research Park,
Downtown, Lake Nona, Rosen) and is at least as precise; strictly more precise when the original was already
near campus. Daytona and Cocoa help choose between same-named streets but don't confirm a correction, so
a Main Campus typo can't land near Cocoa. The method says what it was read as, e.g.
`county address, read as MENSA LN`. Some UCF reports really are off campus, so the original result stands
when no correction lands nearby.

New street types or abbreviations must not change how names already in the map data read (`TRACE` is in
`CYPRESS TRACE CIR`); the map data's street keys are computed when it is loaded.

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
| UCF | 2,877 | 0% | 95.8% | exact address (65%), intersection (11%) |

For UCF, county points are a median 26 m from the coordinates the monorepo stored with Google.
Most of the UCF locations still not placed are campus lots and landmarks (`B-8 LOT`, `MEMORY MALL`),
which belong in `places`.

## Places: names and corrections

The `places` table is the hand-maintained list, edited with SQL; nothing in this repo needs to change.
Each row has a `pattern`, a `match` rule and a name, coordinates, or both:

| match | matches when | use it for |
|---|---|---|
| `exact` | the cleaned location text equals the pattern | fixing one location |
| `contains` | the pattern appears in it | lots and codes like `B8` |
| `fuzzy` | every word of the pattern is within one typo of a word in it, house numbers equal | campus addresses (`12491 UNIVERSITY BLVD` → Garage A) |

The most specific place wins: `exact`, then the longest `contains`, then `fuzzy` in table order.
`applies_to` limits a place to `ucf`, `orlando` or `orange` (NULL: all).

- **Names** are looked up when the views are read, so `UPDATE places SET name = ...` shows everywhere at once.
- **Coordinates** on a place override the reference data for matching locations.
- Adding, deleting or changing a place's pattern, match or coordinates notifies the geocoder, which
  relinks names and redoes the affected locations within seconds.

`setup` loads a starting list (the monorepo's campus addresses and fixed coordinates) into an empty table only.

## Names from the map data

When a location is placed at an exact address and OpenStreetMap names what's there (`McDonald's`,
`Millican Hall`), the location keeps that name in `map_name`. The views show a `places` name first,
then the map name, then the address, so a hand-set name always wins and a wrong OSM name is fixed
with a `places` row (or better, in OpenStreetMap). An address with several differently named things
at one number gets no name. Names refresh with the monthly OSM reload.

For UCF, a house number that isn't on the street but is with two neighbouring digits swapped
(`4021 EAST PLAZA DR` for 4201) is read as that address, but only when it's a real address near an
Orlando-area campus. The method says so: `county address, read as #4201`.

## Street aliases

`street_aliases` holds street names a source uses that no map has, and the street they mean. It's data,
edited like `places`, not code:

| applies_to | written | means |
|---|---|---|
| ucf | `RESEARCH PARK` | `RESEARCH PKWY` |
| ucf | `GREEK PARK` | `GREEK PARK DR` |
| ucf | `AQUARIUS DR` | `AQUARIUS AGORA DR` |

Both sides are compared after normalizing (directions apart, `ROAD` = `RD`), so one row covers
`RESEARCH PARK N` and `RESEARCH PARK S`. A typo of an alias works too (`AQUARUS DR`). Results that used one
say `via street alias`. A change notifies the geocoder, which redoes the locations that use the name.

## Reading the results

Readers use the views, not the location tables:

| View | Rows |
|---|---|
| `ucf_crimes_geo` | every UCF case with `lat`, `lng` and `place` (the text to show: a place name, else the address) |
| `orlando_calls_geo`, `orange_calls_geo` | every call with `time`, `lat`, `lng` and `place` |

`crimes` holds only the crime log as published, and every coordinate comes from the geocoder: a case
it couldn't place has no coordinates and shows its address. The old loader's Google coordinates and
place names are kept for history in `archive.crimes_legacy_geo`, and nothing reads them. Grant readers
`SELECT` on the views (and on `places` to list names).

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
uv run src setup                     # tables, starting places and street aliases, views, triggers
uv run src reference all             # county (~3 min), TIGER, OSM
uv run src listen                    # the service; or `geocode [ucf|orlando|orange|all]` for a one-off run
uv run pytest
```

`setup` can be run again at any time; it keeps data and readers' grants. Its last step adds triggers to the
importers' raw tables, which only an account that owns them (or the database admin) can do. Run as the
geocoder's own account, everything before that step is applied and the trigger step fails; if the triggers
haven't changed, that's harmless, otherwise apply `sql/triggers.sql` as the admin.

Schedule `reference all` monthly (see above). Logs go to stderr, at journal priorities under systemd.
