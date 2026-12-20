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
