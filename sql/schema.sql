-- PoC-G: esquema minimo de prueba (C.3). NO es la migracion definitiva.
-- Sin RLS, sin triggers de produccion, sin claves compuestas. Claves foraneas reales.
-- Desviaciones respecto a C.3 (documentadas en docs/DESVIACIONES.md):
--   D-2: invitations.membership_id (necesario para "invitaciones de M", R6).
--   D-5: indices sobre columnas de FK (infraestructura de prueba).
CREATE TABLE organizations (
  id uuid PRIMARY KEY,
  status text NOT NULL CHECK (status IN ('active','suspended')),
  mode text NOT NULL DEFAULT 'invite_only'                       -- v0.3.8: modo de canje de C6 (DISENO_v038 §7.1)
       CHECK (mode IN ('invite_only','code_with_approval','code_auto'))
);
CREATE TABLE profiles (
  id uuid PRIMARY KEY,
  account_status text NOT NULL CHECK (account_status IN ('provisioned','active'))   -- v0.3.8 X1: 'pending' -> 'provisioned'
);
CREATE TABLE memberships (
  id uuid PRIMARY KEY,
  organization_id uuid NOT NULL REFERENCES organizations(id),
  user_id uuid REFERENCES profiles(id),
  role text NOT NULL CHECK (role IN ('student','teacher','org_admin')),
  status text NOT NULL CHECK (status IN ('pending','active','suspended','removed')),  -- v0.3.8 X1: + 'pending'
  anonymized_at timestamptz,
  anonymize_origin text,
  anonymize_deferred_reason text
);
CREATE TABLE classes (
  id uuid PRIMARY KEY,
  organization_id uuid NOT NULL REFERENCES organizations(id),
  teacher_membership_id uuid NOT NULL REFERENCES memberships(id),
  status text NOT NULL CHECK (status IN ('active','archived')),
  -- v0.3.8 etapa 4c (ENMIENDA E2): limite base de plazas de la clase; NULL = sin configurar (INTERNAL). 25 es el ejemplo de
  -- producto (Ignacio, 2026-12-18); el valor real vendra del plan. Inmutable en la PoC (la guardia lo congela).
  seat_base integer DEFAULT 25 CHECK (seat_base IS NULL OR seat_base >= 0)
);
-- v0.3.8 etapa 4c (ENMIENDA E3): paquetes de plazas extra de una clase. Solo cuentan los 'active' no vencidos (expires_at > t).
CREATE TABLE class_seat_packs (
  id uuid PRIMARY KEY,
  class_id uuid NOT NULL REFERENCES classes(id),
  seats integer NOT NULL CHECK (seats > 0),
  status text NOT NULL CHECK (status IN ('active','cancelled')),
  expires_at timestamptz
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
  use_count integer NOT NULL DEFAULT 0,
  max_uses integer CHECK (max_uses IS NULL OR max_uses > 0)      -- v0.3.8 DA-4: NULL = ilimitado
);
CREATE TABLE invitations (
  id uuid PRIMARY KEY,
  class_id uuid REFERENCES classes(id),
  membership_id uuid REFERENCES memberships(id),   -- D-2
  status text NOT NULL CHECK (status IN ('pending','accepted','revoked')),   -- v0.3.8 DA-2: + 'revoked' (B2, REVOKE_INV)
  expires_at timestamptz NOT NULL                                            -- v0.3.8 DA-2: vencida = expires_at <= t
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
CREATE INDEX ON class_seat_packs (class_id);
CREATE INDEX ON invitations (membership_id);
CREATE INDEX ON conversations (student_membership_id);
CREATE INDEX ON help_turns (conversation_id);
-- O-1 (aprobado): indice parcial para el job de caducidad J-expire (turnos reserved por vencimiento)
CREATE INDEX help_turns_reserved_expiry ON help_turns (expires_at) WHERE status = 'reserved';
-- K-2 (v0.3.6) + R-1 (v0.3.8 etapa 4c): como mucho UNA membresia viva por (organizacion, usuario, ROL). Red de seguridad del
-- protocolo de la ranura (docs/DECISIONES_v036.md §2): con la ranura R3 sub 0 nunca debe dispararse; si salta (23505) es un defecto.
-- Permite que un usuario anonimizado vuelva con una membresia NUEVA (la anonimizada queda fuera del indice).
CREATE UNIQUE INDEX memberships_live_org_user_role ON memberships (organization_id, user_id, role)
  WHERE anonymized_at IS NULL AND user_id IS NOT NULL;

-- T-1..T-3 (v0.3.6): instante efectivo. Las operaciones lo toman con una sentencia POSTERIOR a su ultimo bloqueo.
-- En toda la bateria es clock_timestamp(). `pocg.fixed_clock` SOLO lo fija la prueba de frontera T-P2-3 en su sesion.
CREATE FUNCTION pocg_clock() RETURNS timestamptz LANGUAGE sql VOLATILE
  AS $$ SELECT coalesce(nullif(current_setting('pocg.fixed_clock', true), '')::timestamptz, clock_timestamp()) $$;

-- Mecanismo 'advisory' (solo PoC), claves de 64 bits (v0.3.6, docs/DECISIONES_v036.md §4):
--   clave = ((rango << 3) | sub) << 56  |  hash56
--   byte alto = rango (1..9) y subespacio (0..7): el orden numerico de la clave ES el orden global R1..R9 (y sub dentro
--   del rango); hash56 = 56 bits de md5 del texto del recurso. Tablas que comparten rango usan sub distinto (R6:
--   invitations sub 1, class_join_codes sub 2). R3 sub 0 = ranura (organizacion, usuario) de K-2; R3 sub 1 = membresias.
CREATE FUNCTION pocg_h56(t text) RETURNS bigint LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
  AS $$ SELECT ('x' || substr(md5(t), 1, 14))::bit(56)::bigint $$;
CREATE FUNCTION pocg_akey(rnk int, sub int, u uuid) RETURNS bigint LANGUAGE sql STABLE STRICT PARALLEL SAFE
  AS $$ SELECT ((((rnk << 3) | sub)::bigint) << 56) | pocg_h56(u::text) $$;
-- R-1 (v0.3.8 etapa 4c): la ranura es por (organizacion, usuario, rol).
CREATE FUNCTION pocg_akey_slot(org uuid, usr uuid, rl text) RETURNS bigint LANGUAGE sql STABLE STRICT PARALLEL SAFE
  AS $$ SELECT ((((3 << 3) | 0)::bigint) << 56) | pocg_h56(org::text || '/' || usr::text || '/' || rl) $$;
-- Toma en UNA llamada los bloqueos de un paso, sin duplicados y en orden ascendente de clave. Sin bloque EXCEPTION
-- (TX-5: un bloqueo tomado en una subtransaccion que se deshace se libera); lo comprueba COV-static.
CREATE FUNCTION pocg_alock(keys bigint[], shared boolean) RETURNS int LANGUAGE plpgsql AS $$
DECLARE k bigint; n int := 0;
BEGIN
  FOREACH k IN ARRAY (SELECT coalesce(array_agg(DISTINCT x ORDER BY x), '{}') FROM unnest(keys) AS x) LOOP
    IF shared THEN PERFORM pg_advisory_xact_lock_shared(k); ELSE PERFORM pg_advisory_xact_lock(k); END IF;
    n := n + 1;
  END LOOP;
  RETURN n;
END $$;
