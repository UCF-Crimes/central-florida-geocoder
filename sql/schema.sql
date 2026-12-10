-- Reference data and location tables for the geocoder. Safe to run repeatedly.
-- Street names are stored as normalized keys (streets.street_key): core name plus directions.

-- Address points with exact coordinates: Orange County GIS and OpenStreetMap.
CREATE TABLE IF NOT EXISTS ref_address_points (
    source      text NOT NULL,              -- county | osm
    number      integer NOT NULL,
    street_core text NOT NULL,
    street_dirs text NOT NULL DEFAULT '',
    lat         double precision NOT NULL,
    lng         double precision NOT NULL
);
CREATE INDEX IF NOT EXISTS ref_address_points_street ON ref_address_points (street_core, number);
-- What's at the address, where the map data names it (OpenStreetMap's name tag: "McDonald's").
ALTER TABLE ref_address_points ADD COLUMN IF NOT EXISTS name text;

-- Street pieces with their shape and, where known, house-number range: county GIS, TIGER, OSM.
CREATE TABLE IF NOT EXISTS ref_street_segments (
    id          bigserial PRIMARY KEY,
    source      text NOT NULL,              -- county | tiger | osm
    street_core text NOT NULL,
    street_dirs text NOT NULL DEFAULT '',
    number_lo   integer,                    -- numbers rise from the first point to the last
    number_hi   integer,
    lats        double precision[] NOT NULL,
    lngs        double precision[] NOT NULL
);
CREATE INDEX IF NOT EXISTS ref_street_segments_street ON ref_street_segments (street_core);

-- Points where streets meet. node is an OSM node id ("o123") or a rounded coordinate ("c28.6012,-81.2001").
CREATE TABLE IF NOT EXISTS ref_street_nodes (
    source      text NOT NULL,
    street_core text NOT NULL,
    street_dirs text NOT NULL DEFAULT '',
    node        text NOT NULL,
    lat         double precision NOT NULL,
    lng         double precision NOT NULL
);
CREATE INDEX IF NOT EXISTS ref_street_nodes_street ON ref_street_nodes (street_core, node);

-- When each reference source was last loaded.
CREATE TABLE IF NOT EXISTS ref_loads (
    source    text PRIMARY KEY,
    loaded_at timestamptz NOT NULL,
    rows      integer NOT NULL,
    note      text
);

-- Hand-maintained places: campus lots and buildings, landmarks, corrections. Edit them with SQL;
-- the geocoder picks up changes by itself (see places.sql). A row can carry a name, coordinates, or both:
--   name only:          locations matching the pattern show this name; their coordinates still come
--                       from the reference data. Renaming takes effect at once through the views.
--   coordinates:        locations matching the pattern are placed here, before any reference data.
-- match:  exact     the cleaned location text equals pattern (for fixing one location)
--         contains  pattern appears anywhere in it
--         fuzzy     every word of pattern is within one typo of a word in it, in any order, and
--                   house numbers match exactly (the monorepo's campus address matching)
-- applies_to: ucf, orlando, orange, or NULL for every source.
CREATE TABLE IF NOT EXISTS places (
    id          serial PRIMARY KEY,
    applies_to  text,
    pattern     text NOT NULL,
    match       text NOT NULL CHECK (match IN ('exact', 'contains', 'fuzzy')),
    name        text,
    lat         double precision,
    lng         double precision,
    note        text,
    CHECK ((lat IS NULL) = (lng IS NULL)),
    CHECK (name IS NOT NULL OR lat IS NOT NULL),
    UNIQUE NULLS NOT DISTINCT (applies_to, pattern, match)
);

-- One table per source, keyed by the location exactly as the source published it.
-- precision: exact | block | intersection | street | place.  status: located | not_found | unmappable.
CREATE TABLE IF NOT EXISTS ucf_locations (
    location     text PRIMARY KEY,
    kind         text NOT NULL,
    number       integer,
    number_hi    integer,
    street       text,
    cross_street text,
    display      text,
    lat          double precision,
    lng          double precision,
    precision    text,
    method       text,
    status       text NOT NULL,
    rules        integer NOT NULL,
    geocoded_at  timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS orlando_locations (LIKE ucf_locations INCLUDING ALL);
CREATE TABLE IF NOT EXISTS orange_locations (LIKE ucf_locations INCLUDING ALL);

-- Each location links to the place whose name it shows (method "place <id>" when a place also set
-- its coordinates). Upgrades older tables, which stored a copy of the name and used known_places.
ALTER TABLE ucf_locations ADD COLUMN IF NOT EXISTS place_id integer REFERENCES places (id) ON DELETE SET NULL;
ALTER TABLE orlando_locations ADD COLUMN IF NOT EXISTS place_id integer REFERENCES places (id) ON DELETE SET NULL;
ALTER TABLE orange_locations ADD COLUMN IF NOT EXISTS place_id integer REFERENCES places (id) ON DELETE SET NULL;
-- The map data's name for what's at the exact address (OpenStreetMap), shown when no place names it.
ALTER TABLE ucf_locations ADD COLUMN IF NOT EXISTS map_name text;
ALTER TABLE orlando_locations ADD COLUMN IF NOT EXISTS map_name text;
ALTER TABLE orange_locations ADD COLUMN IF NOT EXISTS map_name text;
-- The views can only be dropped while upgrading from the old place column: dropping them on every
-- setup would also drop the SELECT grants readers have on them.
DO $upgrade$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name IN ('ucf_locations', 'orlando_locations', 'orange_locations') AND column_name = 'place') THEN
        DROP VIEW IF EXISTS ucf_crimes_geo, orlando_calls_geo, orange_calls_geo;
    END IF;
END
$upgrade$;
ALTER TABLE ucf_locations DROP COLUMN IF EXISTS place;
ALTER TABLE orlando_locations DROP COLUMN IF EXISTS place;
ALTER TABLE orange_locations DROP COLUMN IF EXISTS place;
DROP TABLE IF EXISTS known_places;
