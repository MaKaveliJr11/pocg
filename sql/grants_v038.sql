-- PoC-G v0.3.8: privilegios por esquema (docs/DISENO_v038.md §12.3, DR6-1 y DR6-3b).
-- Lo ejecuta el propietario (pocg_owner) con search_path = <esquema>. {schema} lo sustituye el instalador.
-- pocg_app:     operaciones. Lee y escribe; SIN DELETE, TRUNCATE, TRIGGER, REFERENCES ni CREATE.
-- pocg_fixture: datos de prueba y reinicio. Puede borrar y truncar; NO puede activar 'replica'.
-- pocg_inject:  solo inyeccion explicita de corrupcion (con 'replica'). Sin DELETE ni TRUNCATE.
REVOKE ALL ON SCHEMA {schema} FROM PUBLIC;
GRANT USAGE ON SCHEMA {schema} TO pocg_app, pocg_fixture, pocg_inject;

REVOKE ALL ON ALL TABLES IN SCHEMA {schema} FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA {schema} TO pocg_app;
GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA {schema} TO pocg_fixture;
GRANT SELECT, INSERT, UPDATE ON profiles, memberships, class_enrollments, invitations, class_join_codes TO pocg_inject;
GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO pocg_inject;

-- Funciones del protocolo (pocg_clock, pocg_akey*, pocg_alock, pocg_has_*, pocg_guard*): EXECUTE por defecto a PUBLIC.
-- Las funciones de V13 tienen EXECUTE revocado a PUBLIC y NO se conceden: no se llaman directamente
-- (si PostgreSQL exigiera EXECUTE al disparar, los casos pos-* de INT-V13-perm fallarian con 42501: caso perm-exec).
