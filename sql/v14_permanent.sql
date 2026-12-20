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
