-- Guardia de cobertura del protocolo de bloqueos de aviso (SOLO PoC-G, mecanismo 'advisory'; no es produccion).
-- Activa solo en sesiones con pocg.guard = 'on' (sesiones de operaciones del arnes); las conexiones de datos de prueba no la activan.
-- Cada escritura sobre una relacion P1/P2 exige que la transaccion que escribe POSEA el bloqueo de aviso del protocolo
-- (docs/COBERTURA_ADVISORY.md). Si falta: ERROR SQLSTATE PX001 'POCG_GUARD ...' y la transaccion se deshace.

-- objid de pg_locks es oid (sin signo): se compara con la clave de 32 bits con signo pasada a bigint & 0xffffffff.
CREATE FUNCTION pocg_has_alock(ns int, u uuid, need_x boolean) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT u IS NOT NULL AND EXISTS (
    SELECT 1 FROM pg_locks
    WHERE pid = pg_backend_pid() AND locktype = 'advisory' AND granted
      AND classid = ns::oid AND objid = ((pocg_akey(u)::bigint) & 4294967295)::oid AND objsubid = 2
      AND (mode = 'ExclusiveLock' OR (NOT need_x AND mode = 'ShareLock')))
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
  ELSIF TG_TABLE_NAME = 'class_enrollments' THEN
    IF TG_OP = 'INSERT' THEN                                  -- C6, C7, B3, B7: P1 nueva
      IF NOT pocg_has_alock(3, NEW.student_membership_id, false) THEN miss := array_append(miss, 'R3 C/X estudiante'::text); END IF;
      IF NOT pocg_has_alock(4, NEW.class_id, false)              THEN miss := array_append(miss, 'R4 C/X clase'::text); END IF;
    ELSE                                                      -- C8, UNENROLL, E8a (K-7): cambio de P1
      IF NOT pocg_has_alock(7, NEW.id, true)                     THEN miss := array_append(miss, 'R7 X inscripcion'::text); END IF;
      IF NOT pocg_has_alock(3, NEW.student_membership_id, false) THEN miss := array_append(miss, 'R3 C/X estudiante'::text); END IF;
    END IF;
  ELSIF TG_TABLE_NAME = 'classes' THEN
    IF TG_OP = 'INSERT' THEN                                  -- C1
      IF NOT pocg_has_alock(3, NEW.teacher_membership_id, false) THEN miss := array_append(miss, 'R3 C/X titular'::text); END IF;
    ELSE                                                      -- C3, C4, ARCHIVE
      IF NOT pocg_has_alock(4, NEW.id, true)                     THEN miss := array_append(miss, 'R4 X clase'::text); END IF;
      IF NOT pocg_has_alock(3, NEW.teacher_membership_id, false) THEN miss := array_append(miss, 'R3 C/X titular'::text); END IF;
    END IF;
  ELSIF TG_TABLE_NAME = 'memberships' THEN
    IF TG_OP = 'UPDATE' AND NOT pocg_has_alock(3, NEW.id, true) THEN miss := array_append(miss, 'R3 X membresia'::text); END IF;  -- E8a, B7
  ELSIF TG_TABLE_NAME = 'profiles' THEN
    IF TG_OP = 'UPDATE' AND NOT pocg_has_alock(2, NEW.id, true) THEN miss := array_append(miss, 'R2 X perfil'::text); END IF;     -- B7
  ELSIF TG_TABLE_NAME = 'invitations' THEN
    IF TG_OP = 'UPDATE' AND NOT pocg_has_alock(6, NEW.id, true) THEN miss := array_append(miss, 'R6 X invitacion'::text); END IF; -- B3, B7
  ELSIF TG_TABLE_NAME = 'class_join_codes' THEN
    IF TG_OP = 'UPDATE' AND NOT pocg_has_alock(6, NEW.id, true) THEN miss := array_append(miss, 'R6 X codigo'::text); END IF;     -- C6
  ELSIF TG_TABLE_NAME = 'conversations' THEN
    IF TG_OP = 'INSERT' AND NOT pocg_has_alock(3, NEW.student_membership_id, false) THEN                       -- F1
      miss := array_append(miss, 'R3 C/X estudiante'::text);
    END IF;
  ELSIF TG_TABLE_NAME = 'help_turns' THEN
    SELECT v.student_membership_id INTO s FROM conversations v WHERE v.id = NEW.conversation_id;
    IF TG_OP = 'INSERT' THEN                                  -- F1: P2 nueva
      IF NOT pocg_has_alock(8, NEW.conversation_id, true) THEN miss := array_append(miss, 'R8 X conversacion'::text); END IF;
      IF NOT pocg_has_alock(3, s, false)                   THEN miss := array_append(miss, 'R3 C/X estudiante'::text); END IF;
    ELSIF OLD.status = 'reserved' AND NEW.status = 'expired' AND OLD.expires_at <= now() AND NEW.expires_at = OLD.expires_at THEN
      NULL;  -- J-expire: unica transicion permitida sin bloqueos (vencido -> expired; no cambia P1/P2: RESOLUCION_v035 §1.3)
    ELSE                                                      -- TURN_END (y cualquier otro cambio de turno)
      IF NOT pocg_has_alock(9, NEW.id, true) THEN miss := array_append(miss, 'R9 X turno'::text); END IF;
    END IF;
  END IF;
  IF cardinality(miss) > 0 THEN
    RAISE EXCEPTION 'POCG_GUARD % %: falta %', TG_OP, TG_TABLE_NAME, array_to_string(miss, ', ')
      USING ERRCODE = 'PX001';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;

CREATE TRIGGER pocg_guard BEFORE INSERT OR UPDATE OR DELETE ON class_enrollments FOR EACH ROW EXECUTE FUNCTION pocg_guard();
CREATE TRIGGER pocg_guard BEFORE INSERT OR UPDATE OR DELETE ON classes           FOR EACH ROW EXECUTE FUNCTION pocg_guard();
CREATE TRIGGER pocg_guard BEFORE UPDATE OR DELETE ON memberships                 FOR EACH ROW EXECUTE FUNCTION pocg_guard();
CREATE TRIGGER pocg_guard BEFORE UPDATE OR DELETE ON profiles                    FOR EACH ROW EXECUTE FUNCTION pocg_guard();
CREATE TRIGGER pocg_guard BEFORE UPDATE OR DELETE ON invitations                 FOR EACH ROW EXECUTE FUNCTION pocg_guard();
CREATE TRIGGER pocg_guard BEFORE UPDATE OR DELETE ON class_join_codes            FOR EACH ROW EXECUTE FUNCTION pocg_guard();
CREATE TRIGGER pocg_guard BEFORE INSERT OR UPDATE OR DELETE ON conversations     FOR EACH ROW EXECUTE FUNCTION pocg_guard();
CREATE TRIGGER pocg_guard BEFORE INSERT OR UPDATE OR DELETE ON help_turns        FOR EACH ROW EXECUTE FUNCTION pocg_guard();
