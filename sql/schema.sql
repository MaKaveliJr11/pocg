-- PoC-G: esquema minimo de prueba (C.3). NO es la migracion definitiva.
-- Sin RLS, sin triggers de produccion, sin claves compuestas. Claves foraneas reales.
-- Desviaciones respecto a C.3 (documentadas en docs/DESVIACIONES.md):
--   D-2: invitations.membership_id (necesario para "invitaciones de M", R6).
--   D-5: indices sobre columnas de FK (infraestructura de prueba).
CREATE TABLE organizations (
  id uuid PRIMARY KEY,
  status text NOT NULL CHECK (status IN ('active','suspended'))
);
CREATE TABLE profiles (
  id uuid PRIMARY KEY,
  account_status text NOT NULL CHECK (account_status IN ('pending','active'))
);
CREATE TABLE memberships (
  id uuid PRIMARY KEY,
  organization_id uuid NOT NULL REFERENCES organizations(id),
  user_id uuid REFERENCES profiles(id),
  role text NOT NULL CHECK (role IN ('student','teacher','org_admin')),
  status text NOT NULL CHECK (status IN ('active','suspended','removed')),
  anonymized_at timestamptz,
  anonymize_origin text,
  anonymize_deferred_reason text
);
CREATE TABLE classes (
  id uuid PRIMARY KEY,
  organization_id uuid NOT NULL REFERENCES organizations(id),
  teacher_membership_id uuid NOT NULL REFERENCES memberships(id),
  status text NOT NULL CHECK (status IN ('active','archived'))
);
CREATE TABLE assignments (
  id uuid PRIMARY KEY,
  class_id uuid NOT NULL REFERENCES classes(id),
  status text NOT NULL CHECK (status IN ('draft','published'))
);
CREATE TABLE class_enrollments (
  id uuid PRIMARY KEY,
  class_id uuid NOT NULL REFERENCES classes(id),
  student_membership_id uuid NOT NULL REFERENCES memberships(id),
  status text NOT NULL CHECK (status IN ('pending','active','removed')),
  removal_reason text,
  removed_at timestamptz,
  UNIQUE (class_id, student_membership_id)
);
CREATE TABLE class_join_codes (
  id uuid PRIMARY KEY,
  class_id uuid NOT NULL REFERENCES classes(id),
  status text NOT NULL CHECK (status IN ('active','revoked')),
  expires_at timestamptz NOT NULL,
  use_count integer NOT NULL DEFAULT 0
);
CREATE TABLE invitations (
  id uuid PRIMARY KEY,
  class_id uuid REFERENCES classes(id),
  membership_id uuid REFERENCES memberships(id),   -- D-2
  status text NOT NULL CHECK (status IN ('pending','accepted'))
);
CREATE TABLE conversations (
  id uuid PRIMARY KEY,
  assignment_id uuid NOT NULL REFERENCES assignments(id),
  student_membership_id uuid NOT NULL REFERENCES memberships(id),
  content_state text NOT NULL DEFAULT 'available' CHECK (content_state IN ('available','purging','purged')),
  UNIQUE (assignment_id, student_membership_id)
);
CREATE TABLE help_turns (
  id uuid PRIMARY KEY,
  conversation_id uuid NOT NULL REFERENCES conversations(id),
  status text NOT NULL CHECK (status IN ('reserved','committed','released','expired')),
  expires_at timestamptz NOT NULL
);
-- D-5: indices de infraestructura de prueba (no cambian la semantica de bloqueos de fila)
CREATE INDEX ON memberships (organization_id);
CREATE INDEX ON classes (teacher_membership_id);
CREATE INDEX ON classes (organization_id);
CREATE INDEX ON assignments (class_id);
CREATE INDEX ON class_enrollments (student_membership_id);
CREATE INDEX ON class_join_codes (class_id);
CREATE INDEX ON invitations (membership_id);
CREATE INDEX ON conversations (student_membership_id);
CREATE INDEX ON help_turns (conversation_id);
-- O-1 (aprobado): indice parcial para el job de caducidad J-expire (turnos reserved por vencimiento)
CREATE INDEX help_turns_reserved_expiry ON help_turns (expires_at) WHERE status = 'reserved';
-- Mecanismo 'advisory' (v0.3.1 §3.1, solo PoC): clave de 32 bits de un uuid para pg_advisory_xact_lock(ns, clave).
-- Es una funcion de PRUEBA del entorno aislado; no es una funcion de produccion.
CREATE FUNCTION pocg_akey(u uuid) RETURNS int LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
  AS $$ SELECT ('x' || substr(md5(u::text), 1, 8))::bit(32)::int $$;
-- Mecanismo 'advisory' (solo PoC): toma en UNA llamada los bloqueos de aviso de un paso, en orden ascendente de clave.
CREATE FUNCTION pocg_alock(ns int, keys int[], shared boolean) RETURNS int LANGUAGE plpgsql AS $$
DECLARE k int; n int := 0;
BEGIN
  FOREACH k IN ARRAY (SELECT coalesce(array_agg(DISTINCT x ORDER BY x), '{}') FROM unnest(keys) AS x) LOOP
    IF shared THEN PERFORM pg_advisory_xact_lock_shared(ns, k); ELSE PERFORM pg_advisory_xact_lock(ns, k); END IF;
    n := n + 1;
  END LOOP;
  RETURN n;
END $$;
