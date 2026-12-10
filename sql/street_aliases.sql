-- Street names a source uses that no map has, and the street they mean. Edited by hand like places:
-- a change notifies the geocoder, which redoes the locations that use the name.
--   UPDATE street_aliases SET means = 'RESEARCH PKWY' WHERE written = 'RESEARCH PARK';
-- Both sides are compared after normalising (ROAD = RD, directions apart), so one row covers
-- RESEARCH PARK, RESEARCH PARK N and so on.

CREATE TABLE IF NOT EXISTS street_aliases (
    id serial PRIMARY KEY,
    applies_to text CHECK (applies_to IN ('ucf', 'orlando', 'orange')),  -- NULL: every source
    written text NOT NULL CHECK (written = upper(written)),
    means text NOT NULL CHECK (means = upper(means)),
    note text,
    UNIQUE NULLS NOT DISTINCT (applies_to, written)
);

INSERT INTO street_aliases (applies_to, written, means, note)
SELECT * FROM (VALUES
    ('ucf', 'RESEARCH PARK', 'RESEARCH PKWY', 'UCF PD writes Research Parkway as Research Park'),
    ('ucf', 'GREEK PARK', 'GREEK PARK DR', 'Greek Park Drive, by the fraternity and sorority houses'),
    ('ucf', 'AQUARIUS DR', 'AQUARIUS AGORA DR', 'UCF PD drops the Agora')
) AS seed (applies_to, written, means, note)
WHERE NOT EXISTS (SELECT 1 FROM street_aliases);

CREATE OR REPLACE FUNCTION notify_street_aliases() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('geocode', 'aliases');
    RETURN NULL;
END
$$;

DROP TRIGGER IF EXISTS street_aliases_changed ON street_aliases;
CREATE TRIGGER street_aliases_changed AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON street_aliases
    FOR EACH STATEMENT EXECUTE FUNCTION notify_street_aliases();
