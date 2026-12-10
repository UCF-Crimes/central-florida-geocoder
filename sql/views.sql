-- What readers (the Discord bot, social posting, the website) use: each record with its coordinates
-- and the text to show for its location. Names come from places when read, so renames show at once.
-- Until the geocoder places every UCF location, cases it couldn't place fall back to the
-- coordinates and place name the old loader got from Google, kept in archive.crimes_legacy_geo
-- (crimes itself holds only the crime log as published). Where that table doesn't exist, as on a
-- fresh install, there is no fallback. Drop the fallback here once nothing relies on it.
-- Grant readers SELECT on these views (and places, for listing names).

DO $setup$
BEGIN
    IF to_regclass('archive.crimes_legacy_geo') IS NOT NULL THEN
        EXECUTE $view$
            CREATE OR REPLACE VIEW ucf_crimes_geo AS
            SELECT c.case_id, c.title, c.disposition, c.campus, c.address, c.report_dt, c.start_dt, c.end_dt,
                   COALESCE(l.lat, a.lat) AS lat,
                   COALESCE(l.lng, a.lng) AS lng,
                   COALESCE(p.name, a.place::text, l.display, c.address) AS place,
                   l.display, l.precision, l.status
            FROM crimes c
            LEFT JOIN ucf_locations l ON l.location = c.address
            LEFT JOIN places p ON p.id = l.place_id
            LEFT JOIN archive.crimes_legacy_geo a ON a.case_id = c.case_id
        $view$;
    ELSE
        EXECUTE $view$
            CREATE OR REPLACE VIEW ucf_crimes_geo AS
            SELECT c.case_id, c.title, c.disposition, c.campus, c.address, c.report_dt, c.start_dt, c.end_dt,
                   l.lat, l.lng,
                   COALESCE(p.name, l.display, c.address) AS place,
                   l.display, l.precision, l.status
            FROM crimes c
            LEFT JOIN ucf_locations l ON l.location = c.address
            LEFT JOIN places p ON p.id = l.place_id
        $view$;
    END IF;
END
$setup$;

CREATE OR REPLACE VIEW orlando_calls_geo AS
SELECT r.incident, r.date AS time, r.description, r.location, r.district,
       l.lat, l.lng, COALESCE(p.name, l.display, r.location) AS place, l.display, l.precision, l.status
FROM orlando_crimes r
LEFT JOIN orlando_locations l ON l.location = r.location
LEFT JOIN places p ON p.id = l.place_id;

CREATE OR REPLACE VIEW orange_calls_geo AS
SELECT r.incident, r.entrytime AS time, r.description, r.location, r.sector, r.zone, r.rd,
       l.lat, l.lng, COALESCE(p.name, l.display, r.location) AS place, l.display, l.precision, l.status
FROM orange_crimes r
LEFT JOIN orange_locations l ON l.location = r.location
LEFT JOIN places p ON p.id = l.place_id;
