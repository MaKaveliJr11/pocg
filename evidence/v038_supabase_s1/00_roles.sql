-- PoC-G v0.3.8 fase S1 (Supabase): roles separados (DR6-1, DR6-3b). Sin LOGIN en S1: el conector usa SET ROLE.
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['pocg_owner','pocg_app','pocg_fixture','pocg_inject','pocg_observer'] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS', r);
    END IF;
    EXECUTE format('GRANT %I TO postgres WITH SET TRUE, INHERIT FALSE', r);
  END LOOP;
END $$;
