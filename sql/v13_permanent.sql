-- PoC-G v0.3.8: restricciones permanentes de V13 (docs/DISENO_v038.md §12.2, DR5-2).
-- V13: un perfil 'provisioned' solo tiene membresias vivas (anonymized_at IS NULL) en estado 'pending'.
-- Se instala DESPUES de schema.sql y v038_states.sql y ANTES de guard_advisory.sql, por el rol propietario (pocg_owner).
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
