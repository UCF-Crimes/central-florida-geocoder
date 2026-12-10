-- Tell the geocoder when a source has new or changed locations.
-- One notification per statement (not per row), carrying only the source name; Postgres also
-- merges identical notifications within a transaction. The trigger does no geocoding itself,
-- so imports stay fast and can't fail because of it.
-- Needs the owner of the raw tables (or a superuser). Tables that don't exist are skipped.

CREATE OR REPLACE FUNCTION notify_geocode() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('geocode', TG_ARGV[0]);
    RETURN NULL;
END
$$;

DO $$
DECLARE
    t record;
BEGIN
    FOR t IN SELECT * FROM (VALUES ('crimes', 'address', 'ucf'),
                                   ('orlando_crimes', 'location', 'orlando'),
                                   ('orange_crimes', 'location', 'orange')) AS v(tbl, col, source)
    LOOP
        IF to_regclass(t.tbl) IS NULL THEN
            RAISE NOTICE 'Skipping triggers on %, which does not exist', t.tbl;
            CONTINUE;
        END IF;
        EXECUTE format('DROP TRIGGER IF EXISTS geocode_insert ON %I', t.tbl);
        EXECUTE format('DROP TRIGGER IF EXISTS geocode_update ON %I', t.tbl);
        EXECUTE format('CREATE TRIGGER geocode_insert AFTER INSERT ON %I FOR EACH STATEMENT EXECUTE FUNCTION notify_geocode(%L)', t.tbl, t.source);
        EXECUTE format('CREATE TRIGGER geocode_update AFTER UPDATE OF %I ON %I FOR EACH STATEMENT EXECUTE FUNCTION notify_geocode(%L)', t.col, t.tbl, t.source);
    END LOOP;
END
$$;
