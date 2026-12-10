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

-- Hand-maintained places: campus lots and buildings, airport codes, corrections.
-- applies_to is ucf, orlando, orange, or NULL for every source; pattern matches the cleaned
-- location text exactly, or as a substring when is_substring.
CREATE TABLE IF NOT EXISTS known_places (
    id           serial PRIMARY KEY,
    applies_to   text,
    pattern      text NOT NULL,
    is_substring boolean NOT NULL DEFAULT false,
    lat          double precision NOT NULL,
    lng          double precision NOT NULL,
    place        text,
    note         text,
    UNIQUE (applies_to, pattern)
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
    place        text,
    precision    text,
    method       text,
    status       text NOT NULL,
    rules        integer NOT NULL,
    geocoded_at  timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS orlando_locations (LIKE ucf_locations INCLUDING ALL);
CREATE TABLE IF NOT EXISTS orange_locations (LIKE ucf_locations INCLUDING ALL);
