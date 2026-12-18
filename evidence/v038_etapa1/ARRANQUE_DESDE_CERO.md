# Arranque desde cero de scripts/pg_start.sh (v0.3.8 etapa 1)

- Instancia aparte: POCG_BASE=/var/lib/pocg_fresh, puerto 54339 (la instancia de trabajo, 54329, no se tocó).
- Arranque 1: initdb + creación de roles + `ALTER DATABASE pocg OWNER TO pocg_owner` + REVOKE de TEMPORARY y CREATE + `GRANT SET ON PARAMETER`. OK.
- Arranque 2 (idempotencia): OK, sin errores (solo el NOTICE ya existente de pg_monitor).
- INT-V13-perm contra esa instancia: 66 PASS, 1 PENDIENTE (retirada de pocg_test, etapa 2) → APROBADO.
- Propietario de la base de datos: pocg_owner. Roles: pocg_app, pocg_fixture, pocg_inject, pocg_owner, pocg_test.
- La instancia se detuvo y se borró después de la prueba.
- Ejecutado el 2026-12-17 con el árbol de trabajo que después se guardó como el commit 7e8c8c9 (mismo código; la prueba corrió justo antes de ese commit).
