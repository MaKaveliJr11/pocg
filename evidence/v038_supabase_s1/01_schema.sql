CREATE SCHEMA pocg_s1 AUTHORIZATION pocg_owner;
SET LOCAL ROLE pocg_owner;
SET LOCAL search_path = pocg_s1;

-- ===== schema.sql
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

-- ===== v13_permanent.sql
-- PoC-G v0.3.8: restricciones permanentes de V13 (docs/DISENO_v038.md §12.2, DR5-2).
-- V13: un perfil 'provisioned' solo tiene membresias vivas (anonymized_at IS NULL) en estado 'pending'.
-- Se instala DESPUES de schema.sql y ANTES de guard_advisory.sql, por el rol propietario (pocg_owner).
-- Independiente de pocg.guard. Previene violaciones NUEVAS; no detecta ni repara la corrupcion preexistente (§6.2.2).
-- Los nombres 'pocg_a_v13_*' hacen que se ejecuten antes que 'pocg_guard' (orden alfabetico de disparadores).

-- T-V13-1: un perfil no vuelve a 'provisioned' y su id es inmutable.
CREATE FUNCTION pocg_v13_profile_check() RETURNS trigger
  LANGUAGE plpgsql
  VOLATILE
  SECURITY INVOKER
  SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
  IF NEW.id IS DISTINCT FROM OLD.id THEN
    RAISE EXCEPTION 'V13: profiles.id es inmutable'
      USING ERRCODE = '23514', CONSTRAINT = 'v13_profile_id_immutable',
            DETAIL = format('old=%s new=%s', OLD.id, NEW.id);
  END IF;
  IF NEW.account_status = 'provisioned'
     AND OLD.account_status IS DISTINCT FROM 'provisioned' THEN
    RAISE EXCEPTION 'V13: un perfil no puede volver a provisioned'
      USING ERRCODE = '23514', CONSTRAINT = 'v13_profile_no_return_to_provisioned',
            DETAIL = format('profile=%s old=%s', OLD.id, OLD.account_status);
  END IF;
  RETURN NEW;
END
$$;

CREATE TRIGGER pocg_a_v13_profile
  BEFORE UPDATE ON profiles
  FOR EACH ROW EXECUTE FUNCTION pocg_v13_profile_check();

-- T-V13-2: ninguna membresia viva y no 'pending' de un perfil que no este 'active'.
CREATE FUNCTION pocg_v13_membership_check() RETURNS trigger
  LANGUAGE plpgsql
  VOLATILE
  SECURITY INVOKER
  SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
  st text;
BEGIN
  IF NEW.user_id IS NULL OR NEW.anonymized_at IS NOT NULL OR NEW.status = 'pending' THEN
    RETURN NEW;
  END IF;
  -- Tabla calificada con el esquema de la tabla que dispara: ni search_path ni pg_temp pueden sustituirla.
  EXECUTE format('SELECT p.account_status FROM %I.profiles AS p WHERE p.id = $1', TG_TABLE_SCHEMA)
    INTO st
    USING NEW.user_id;
  IF st IS NULL THEN
    RAISE EXCEPTION 'V13: perfil inexistente o no visible para la membresia'
      USING ERRCODE = '23514', CONSTRAINT = 'v13_profile_unknown',
            DETAIL = format('membership=%s user=%s status=%s', NEW.id, NEW.user_id, NEW.status);
  ELSIF st <> 'active' THEN
    RAISE EXCEPTION 'V13: membresia viva no pending de un perfil no activo'
      USING ERRCODE = '23514', CONSTRAINT = 'v13_provisioned_profile',
            DETAIL = format('membership=%s user=%s status=%s profile=%s', NEW.id, NEW.user_id, NEW.status, st);
  END IF;
  RETURN NEW;
END
$$;

CREATE TRIGGER pocg_a_v13_membership
  BEFORE INSERT OR UPDATE ON memberships
  FOR EACH ROW EXECUTE FUNCTION pocg_v13_membership_check();

REVOKE ALL ON FUNCTION pocg_v13_profile_check() FROM PUBLIC;
REVOKE ALL ON FUNCTION pocg_v13_membership_check() FROM PUBLIC;

-- ===== v14_permanent.sql
-- PoC-G v0.3.8 etapa 4c: candado permanente de V14 (docs/ENMIENDA_v038_4c.md E5).
-- V14: ninguna inscripcion 'active' de una membresia 'pending', y ninguna inscripcion 'pending'/'active' de una membresia
-- 'removed'. Disparadores de restriccion DIFERIDOS al commit: no estorban a las operaciones que, en la misma transaccion,
-- cambian una fila y despues la otra (B7, C8, E8a, CANCEL_PENDING). Independientes de pocg.guard. Solo session_replication_role
-- = replica (rol pocg_inject, DR6-3b) los salta. Se instalan junto con T-V13 (install_schema(with_v13=True)).

-- T-V14-1: alta o cambio de una inscripcion. Lee la membresia con FOR SHARE: si otra transaccion la esta cambiando, espera a
-- que termine y ve su valor confirmado (no hay hueco entre dos transacciones concurrentes sin coordinar; ENMIENDA E5).
CREATE FUNCTION pocg_v14_enrollment_check() RETURNS trigger
  LANGUAGE plpgsql
  VOLATILE
  SECURITY INVOKER
  SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
  est text; mid uuid; mst text;
BEGIN
  -- Estado ACTUAL de la fila al confirmar (pudo cambiar despues de la sentencia que disparo).
  EXECUTE format('SELECT e.status, e.student_membership_id FROM %I.class_enrollments AS e WHERE e.id = $1', TG_TABLE_SCHEMA)
    INTO est, mid USING NEW.id;
  IF est IS NULL OR est NOT IN ('pending', 'active') THEN
    RETURN NULL;
  END IF;
  EXECUTE format('SELECT m.status FROM %I.memberships AS m WHERE m.id = $1 FOR SHARE', TG_TABLE_SCHEMA)
    INTO mst USING mid;
  IF (mst = 'pending' AND est = 'active') OR mst = 'removed' THEN
    RAISE EXCEPTION 'V14: inscripcion % de una membresia %', est, mst
      USING ERRCODE = '23514', CONSTRAINT = 'v14_enrollment_membership',
            DETAIL = format('enrollment=%s membership=%s', NEW.id, mid);
  END IF;
  RETURN NULL;
END
$$;

CREATE CONSTRAINT TRIGGER pocg_a_v14_enrollment
  AFTER INSERT OR UPDATE OF status, student_membership_id ON class_enrollments
  DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION pocg_v14_enrollment_check();

-- T-V14-2: cambio de estado de una membresia. Rechaza si alguna de sus inscripciones viola V14 con el estado actual.
CREATE FUNCTION pocg_v14_membership_check() RETURNS trigger
  LANGUAGE plpgsql
  VOLATILE
  SECURITY INVOKER
  SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
  mst text; bad uuid;
BEGIN
  EXECUTE format('SELECT m.status FROM %I.memberships AS m WHERE m.id = $1', TG_TABLE_SCHEMA) INTO mst USING NEW.id;
  IF mst IS NULL OR mst NOT IN ('pending', 'removed') THEN
    RETURN NULL;
  END IF;
  EXECUTE format('SELECT e.id FROM %I.class_enrollments AS e WHERE e.student_membership_id = $1 '
                 'AND ((e.status = ''active'') OR ($2 = ''removed'' AND e.status = ''pending'')) LIMIT 1', TG_TABLE_SCHEMA)
    INTO bad USING NEW.id, mst;
  IF bad IS NOT NULL THEN
    RAISE EXCEPTION 'V14: membresia % con inscripciones vivas incompatibles', mst
      USING ERRCODE = '23514', CONSTRAINT = 'v14_membership_enrollments',
            DETAIL = format('membership=%s enrollment=%s', NEW.id, bad);
  END IF;
  RETURN NULL;
END
$$;

CREATE CONSTRAINT TRIGGER pocg_a_v14_membership
  AFTER UPDATE OF status ON memberships
  DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION pocg_v14_membership_check();

REVOKE ALL ON FUNCTION pocg_v14_enrollment_check() FROM PUBLIC;
REVOKE ALL ON FUNCTION pocg_v14_membership_check() FROM PUBLIC;

-- ===== guard_advisory.sql
-- Guardia de cobertura del protocolo de bloqueos de aviso (SOLO PoC-G, mecanismo 'advisory'; no es produccion).
-- v0.3.6: DENEGACION POR DEFECTO. Se instala en TODAS las tablas del esquema (catalogo, no una lista escrita a mano).
-- Activa solo en sesiones con pocg.guard = 'on' (sesiones de operaciones del arnes); las conexiones de datos de prueba no la activan.
-- Cada escritura exige que la transaccion que escribe POSEA los bloqueos de aviso del protocolo (docs/COBERTURA_ADVISORY.md);
-- toda pareja (tabla, operacion) sin regla y todo cambio de columnas de identidad se rechaza. Si falta algo:
-- ERROR SQLSTATE PX001 'POCG_GUARD ...' y la transaccion se deshace.
-- Limites (no son garantias del protocolo): no actua con pocg.guard <> 'on'; no ve DDL; es una herramienta de prueba.

-- Clave de 64 bits en pg_locks (advisory int8): classid = 32 bits altos, objid = 32 bits bajos, objsubid = 1.
CREATE FUNCTION pocg_has_key(k bigint, need_x boolean) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT k IS NOT NULL AND EXISTS (
    SELECT 1 FROM pg_locks
    WHERE pid = pg_backend_pid() AND locktype = 'advisory' AND granted AND objsubid = 1
      AND classid = (k >> 32)::oid AND objid = (k & 4294967295)::oid
      AND (mode = 'ExclusiveLock' OR (NOT need_x AND mode = 'ShareLock')))
$$;
CREATE FUNCTION pocg_has_alock(rnk int, sub int, u uuid, need_x boolean) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT u IS NOT NULL AND pocg_has_key(pocg_akey(rnk, sub, u), need_x)
$$;

CREATE FUNCTION pocg_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  miss text[] := '{}';
  s uuid;
BEGIN
  IF coalesce(current_setting('pocg.guard', true), 'off') <> 'on' THEN
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
  END IF;
  IF TG_OP = 'DELETE' THEN
    miss := array_append(miss, 'DELETE no previsto en el protocolo'::text);

  ELSIF TG_TABLE_NAME = 'memberships' THEN
    IF TG_OP = 'INSERT' THEN                                  -- M1 (alta): R1 org, ranura (org, usuario) X, id nuevo X
      IF NOT pocg_has_alock(1, 1, NEW.organization_id, false) THEN miss := array_append(miss, 'R1 C/X organizacion'::text); END IF;
      IF NEW.user_id IS NOT NULL AND NOT pocg_has_alock(2, 1, NEW.user_id, false) THEN    -- v0.3.7 D5: estado del perfil
        miss := array_append(miss, 'R2 C/X perfil'::text); END IF;
      IF NEW.user_id IS NOT NULL AND NOT pocg_has_key(pocg_akey_slot(NEW.organization_id, NEW.user_id, NEW.role), true) THEN
        miss := array_append(miss, 'R3 X ranura (organizacion, usuario, rol)'::text); END IF;
      IF NOT pocg_has_alock(3, 1, NEW.id, true) THEN miss := array_append(miss, 'R3 X membresia nueva'::text); END IF;
    ELSE                                                      -- E8a, B7, C8, M1 (reactivar)
      IF NOT pocg_has_alock(3, 1, NEW.id, true) THEN miss := array_append(miss, 'R3 X membresia'::text); END IF;
      IF NEW.id <> OLD.id OR NEW.organization_id <> OLD.organization_id OR NEW.user_id IS DISTINCT FROM OLD.user_id
         OR NEW.role <> OLD.role THEN miss := array_append(miss, 'cambio de identidad o de rol no previsto'::text); END IF;
    END IF;
    -- G-V13c (v0.3.8, DISENO_v038 §12.1): una membresia viva y no 'pending' de un perfil exige POSEER R2 (C/X) de ese perfil
    -- y que el perfil, leido aqui, no este 'provisioned'. El valor es redundante con T-V13-2 (que se ejecuta antes, por el
    -- orden de nombres); se conserva para coordinacion y para detectar MUT-V13-PERM-OFF en las sesiones con guardia.
    IF NEW.user_id IS NOT NULL AND NEW.anonymized_at IS NULL AND NEW.status <> 'pending' THEN
      IF NOT pocg_has_alock(2, 1, NEW.user_id, false) THEN
        miss := array_append(miss, 'G-V13c: R2 C/X perfil para membresia viva no pending'::text);
      ELSIF EXISTS (SELECT 1 FROM profiles p WHERE p.id = NEW.user_id AND p.account_status <> 'active') THEN
        miss := array_append(miss, 'G-V13c: perfil no activo para membresia viva no pending'::text);
      END IF;
    END IF;

  ELSIF TG_TABLE_NAME = 'class_enrollments' THEN
    IF TG_OP = 'INSERT' THEN                                  -- C6, C7, B3, B7, M1(clase): P1 nueva
      IF NOT pocg_has_alock(3, 1, NEW.student_membership_id, false) THEN miss := array_append(miss, 'R3 C/X estudiante'::text); END IF;
      IF NOT pocg_has_alock(4, 1, NEW.class_id, false)              THEN miss := array_append(miss, 'R4 C/X clase'::text); END IF;
      -- v0.3.8 4c (ENMIENDA E2): una inscripcion contada (pending/active) nueva exige la clave de capacidad R4^2 X de la clase
      IF NEW.status IN ('pending','active') AND NOT pocg_has_alock(4, 2, NEW.class_id, true) THEN
        miss := array_append(miss, 'R4^2 X capacidad de la clase'::text); END IF;
    ELSE                                                      -- C8, UNENROLL, E8a (K-7), v0.3.7 reactivaciones: cambio de P1
      IF NOT pocg_has_alock(7, 1, NEW.id, true)                     THEN miss := array_append(miss, 'R7 X inscripcion'::text); END IF;
      IF NOT pocg_has_alock(3, 1, NEW.student_membership_id, false) THEN miss := array_append(miss, 'R3 C/X estudiante'::text); END IF;
      IF OLD.status = 'removed' AND NEW.status <> 'removed'         -- v0.3.7: reactivar crea una relacion P1 nueva, como un INSERT
         AND NOT pocg_has_alock(4, 1, NEW.class_id, false)          THEN miss := array_append(miss, 'R4 C/X clase (reactivacion)'::text); END IF;
      IF OLD.status = 'removed' AND NEW.status <> 'removed'         -- v0.3.8 4c: reactivar sube el recuento -> R4^2 X
         AND NOT pocg_has_alock(4, 2, NEW.class_id, true)           THEN miss := array_append(miss, 'R4^2 X capacidad (reactivacion)'::text); END IF;
      IF NEW.id <> OLD.id OR NEW.class_id <> OLD.class_id OR NEW.student_membership_id <> OLD.student_membership_id THEN
        miss := array_append(miss, 'cambio de identidad de la inscripcion no previsto'::text); END IF;
    END IF;

  ELSIF TG_TABLE_NAME = 'classes' THEN
    IF TG_OP = 'INSERT' THEN                                  -- C1
      IF NOT pocg_has_alock(1, 1, NEW.organization_id, false)       THEN miss := array_append(miss, 'R1 C/X organizacion'::text); END IF;
      IF NOT pocg_has_alock(3, 1, NEW.teacher_membership_id, false) THEN miss := array_append(miss, 'R3 C/X titular'::text); END IF;
    ELSE                                                      -- C3, C4, ARCHIVE
      IF NOT pocg_has_alock(4, 1, NEW.id, true)                     THEN miss := array_append(miss, 'R4 X clase'::text); END IF;
      IF NOT pocg_has_alock(3, 1, NEW.teacher_membership_id, false) THEN miss := array_append(miss, 'R3 C/X titular'::text); END IF;
      IF NEW.id <> OLD.id OR NEW.organization_id <> OLD.organization_id THEN
        miss := array_append(miss, 'cambio de identidad de la clase no previsto'::text); END IF;
      IF NEW.seat_base IS DISTINCT FROM OLD.seat_base THEN          -- v0.3.8 4c: congelado hasta que exista el plan
        miss := array_append(miss, 'seat_base inmutable en la PoC'::text); END IF;
    END IF;

  ELSIF TG_TABLE_NAME = 'class_seat_packs' THEN                 -- v0.3.8 4c: ADD_SEATS (INSERT), CANCEL_SEATS (UPDATE)
    IF NOT pocg_has_alock(4, 2, NEW.class_id, true) THEN miss := array_append(miss, 'R4^2 X capacidad de la clase'::text); END IF;
    IF TG_OP = 'INSERT' AND NOT pocg_has_alock(4, 1, NEW.class_id, false) THEN miss := array_append(miss, 'R4 C/X clase'::text); END IF;
    IF TG_OP = 'UPDATE' AND (NEW.id <> OLD.id OR NEW.class_id <> OLD.class_id OR NEW.seats <> OLD.seats
                             OR NEW.expires_at IS DISTINCT FROM OLD.expires_at
                             OR NOT (OLD.status = 'active' AND NEW.status = 'cancelled')) THEN
      miss := array_append(miss, 'cambio de paquete no previsto (solo active -> cancelled)'::text); END IF;

  ELSIF TG_TABLE_NAME = 'profiles' AND TG_OP = 'INSERT' THEN  -- v0.3.8 4c: B5 crea el perfil aprovisionado
    IF NOT pocg_has_alock(2, 1, NEW.id, true) THEN miss := array_append(miss, 'R2 X perfil nuevo'::text); END IF;
    IF NEW.account_status <> 'provisioned' THEN miss := array_append(miss, 'B5 solo crea perfiles provisioned'::text); END IF;

  ELSIF TG_TABLE_NAME = 'profiles' AND TG_OP = 'UPDATE' THEN  -- B7
    IF NOT pocg_has_alock(2, 1, NEW.id, true) THEN miss := array_append(miss, 'R2 X perfil'::text); END IF;
    IF NEW.id <> OLD.id THEN miss := array_append(miss, 'cambio de identidad del perfil'::text); END IF;
    -- G-V13b (v0.3.8): la unica transicion de estado del protocolo es provisioned -> active (B7).
    IF NEW.account_status IS DISTINCT FROM OLD.account_status
       AND NOT (OLD.account_status = 'provisioned' AND NEW.account_status = 'active') THEN
      miss := array_append(miss, 'G-V13b: transicion de perfil no prevista'::text); END IF;

  ELSIF TG_TABLE_NAME = 'invitations' AND TG_OP = 'UPDATE' THEN   -- B3, B7
    IF NOT pocg_has_alock(6, 1, NEW.id, true) THEN miss := array_append(miss, 'R6 X invitacion'::text); END IF;
    IF NEW.id <> OLD.id OR NEW.class_id IS DISTINCT FROM OLD.class_id OR NEW.membership_id IS DISTINCT FROM OLD.membership_id
       OR NEW.expires_at IS DISTINCT FROM OLD.expires_at THEN     -- v0.3.8 DA-2: el vencimiento no lo cambia ninguna operacion
      miss := array_append(miss, 'cambio de identidad o de vencimiento de la invitacion'::text); END IF;

  ELSIF TG_TABLE_NAME = 'organizations' AND TG_OP = 'UPDATE' THEN    -- v0.3.8 ORG_UPDATE (auxiliar): R1 X
    IF NOT pocg_has_alock(1, 1, NEW.id, true) THEN miss := array_append(miss, 'R1 X organizacion'::text); END IF;
    IF NEW.id <> OLD.id THEN miss := array_append(miss, 'cambio de identidad de la organizacion'::text); END IF;

  ELSIF TG_TABLE_NAME = 'class_join_codes' AND TG_OP = 'UPDATE' THEN  -- C6
    IF NOT pocg_has_alock(6, 2, NEW.id, true) THEN miss := array_append(miss, 'R6 X codigo'::text); END IF;
    IF NEW.id <> OLD.id OR NEW.class_id <> OLD.class_id OR NEW.expires_at <> OLD.expires_at
       OR NEW.max_uses IS DISTINCT FROM OLD.max_uses THEN          -- v0.3.8 DA-4: max_uses no lo cambia ninguna operacion
      miss := array_append(miss, 'cambio de identidad, caducidad o max_uses del codigo no previsto'::text); END IF;

  ELSIF TG_TABLE_NAME = 'conversations' AND TG_OP = 'INSERT' THEN    -- F1
    IF NOT pocg_has_alock(3, 1, NEW.student_membership_id, false) THEN miss := array_append(miss, 'R3 C/X estudiante'::text); END IF;

  ELSIF TG_TABLE_NAME = 'help_turns' THEN
    SELECT v.student_membership_id INTO s FROM conversations v WHERE v.id = NEW.conversation_id;
    IF TG_OP = 'INSERT' THEN                                  -- F1: P2 nueva
      IF NOT pocg_has_alock(8, 1, NEW.conversation_id, true) THEN miss := array_append(miss, 'R8 X conversacion'::text); END IF;
      IF NOT pocg_has_alock(3, 1, s, false)                   THEN miss := array_append(miss, 'R3 C/X estudiante'::text); END IF;
    ELSIF NEW.id <> OLD.id OR NEW.conversation_id <> OLD.conversation_id OR NEW.expires_at <> OLD.expires_at THEN
      miss := array_append(miss, 'cambio de identidad o de vencimiento del turno no previsto'::text);
    ELSIF OLD.status = 'reserved' AND NEW.status = 'expired' AND OLD.expires_at <= now() THEN
      NULL;  -- J-expire: unica transicion permitida sin bloqueos (vencido -> expired; no cambia P1/P2: RESOLUCION_v035 §1.3)
    ELSE                                                      -- TURN_END
      IF NOT pocg_has_alock(9, 1, NEW.id, true) THEN miss := array_append(miss, 'R9 X turno'::text); END IF;
    END IF;

  ELSE                                                        -- denegacion por defecto
    miss := array_append(miss, 'escritura sin regla en el protocolo'::text);
  END IF;
  IF cardinality(miss) > 0 THEN
    RAISE EXCEPTION 'POCG_GUARD % %: falta %', TG_OP, TG_TABLE_NAME, array_to_string(miss, ', ')
      USING ERRCODE = 'PX001';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;

CREATE FUNCTION pocg_guard_truncate() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF coalesce(current_setting('pocg.guard', true), 'off') = 'on' THEN
    RAISE EXCEPTION 'POCG_GUARD TRUNCATE %: no previsto en el protocolo', TG_TABLE_NAME USING ERRCODE = 'PX001';
  END IF;
  RETURN NULL;
END $$;

-- Instalacion sobre TODAS las tablas del esquema actual, leidas del catalogo.
DO $$
DECLARE t text;
BEGIN
  FOR t IN SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = current_schema() AND c.relkind = 'r' AND c.relname NOT LIKE 'pocg\_%' ORDER BY 1 LOOP
    EXECUTE format('CREATE TRIGGER pocg_guard BEFORE INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION pocg_guard()', t);
    EXECUTE format('CREATE TRIGGER pocg_guard_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION pocg_guard_truncate()', t);
  END LOOP;
END $$;

-- ===== grants_v038.sql
-- PoC-G v0.3.8: privilegios por esquema (docs/DISENO_v038.md §12.3, DR6-1 y DR6-3b).
-- Lo ejecuta el propietario (pocg_owner) con search_path = <esquema>. pocg_s1 lo sustituye el instalador.
-- pocg_app:     operaciones. Lee y escribe; SIN DELETE, TRUNCATE, TRIGGER, REFERENCES ni CREATE.
-- pocg_fixture: datos de prueba y reinicio. Puede borrar y truncar; NO puede activar 'replica'.
-- pocg_inject:  solo inyeccion explicita de corrupcion (con 'replica'). Sin DELETE ni TRUNCATE.
REVOKE ALL ON SCHEMA pocg_s1 FROM PUBLIC;
GRANT USAGE ON SCHEMA pocg_s1 TO pocg_app, pocg_fixture, pocg_inject;

REVOKE ALL ON ALL TABLES IN SCHEMA pocg_s1 FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA pocg_s1 TO pocg_app;
GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA pocg_s1 TO pocg_fixture;
GRANT SELECT, INSERT, UPDATE ON profiles, memberships, class_enrollments, invitations, class_join_codes TO pocg_inject;
GRANT SELECT ON ALL TABLES IN SCHEMA pocg_s1 TO pocg_inject;

-- Funciones del protocolo (pocg_clock, pocg_akey*, pocg_alock, pocg_has_*, pocg_guard*): EXECUTE por defecto a PUBLIC.
-- Las funciones de V13 tienen EXECUTE revocado a PUBLIC y NO se conceden: no se llaman directamente
-- (si PostgreSQL exigiera EXECUTE al disparar, los casos pos-* de INT-V13-perm fallarian con 42501: caso perm-exec).

-- Etapa 2: pocg_observer (lectura; pg_monitor y pg_signal_backend se conceden a nivel de cluster en pg_start.sh).
GRANT USAGE ON SCHEMA pocg_s1 TO pocg_observer;
GRANT SELECT ON ALL TABLES IN SCHEMA pocg_s1 TO pocg_observer;

-- Tablas auxiliares que el arnes crea DESPUES de instalar (p. ej. cur_target y starv_students de starvation, pocg_wlog de
-- xaudit_dynamic): las crea pocg_owner y reciben los mismos privilegios automaticamente.
ALTER DEFAULT PRIVILEGES FOR ROLE pocg_owner IN SCHEMA pocg_s1 GRANT SELECT, INSERT, UPDATE ON TABLES TO pocg_app;
ALTER DEFAULT PRIVILEGES FOR ROLE pocg_owner IN SCHEMA pocg_s1 GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON TABLES TO pocg_fixture;
ALTER DEFAULT PRIVILEGES FOR ROLE pocg_owner IN SCHEMA pocg_s1 GRANT SELECT ON TABLES TO pocg_observer, pocg_inject;

-- El conector registra la migracion en supabase_migrations con la MISMA sesion: volver al rol original.
RESET ROLE;
RESET search_path;
