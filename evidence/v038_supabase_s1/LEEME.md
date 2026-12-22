# PoC-G v0.3.8 — Validación en Supabase, fase S1 (secuencial, por el conector)

**Estado: S1 APROBADA (32/32 en la corrida s1-2). Esto NO aprueba PoC-G en Supabase**: falta S2 (la batería de
concurrencia completa), que necesita una máquina con red hacia Supabase.

## Entorno
- Proyecto Supabase `pocg-pruebas` (id `jtcozokrgvevddbfxttm`), región us-east-1, **PostgreSQL 17.12** (local: 16.15).
- Acceso: conector MCP de Supabase (`apply_migration` / `execute_sql`), usuario `postgres` de Supabase:
  NO es superusuario; `rolcreaterole = true`; miembro de pg_monitor y pg_signal_backend; `max_connections = 60`;
  aislamiento por defecto read committed. Código: rama `v038-impl` (mismo SQL que la etapa 5, commit 5d7dd30).
- La terminal del espacio de trabajo no llega a Supabase (DNS bloqueado), por eso S1 va por el conector.

## Qué se instaló (migraciones)
| Migración | Contenido |
|---|---|
| `pocg_s1_00_roles` | pocg_owner, pocg_app, pocg_fixture, pocg_inject, pocg_observer (NOLOGIN); `GRANT … TO postgres WITH SET TRUE, INHERIT FALSE` |
| `pocg_s1_01_schema` | esquema `pocg_s1` de pocg_owner: schema.sql + v13_permanent + v14_permanent + guard_advisory + grants_v038 (sin cambios de lógica) |
| `pocg_s1_02_helper_pruebas` | esquema aparte `pocg_t` (solo pruebas): `run_case` y tabla de resultados `s1_res` |
| `pocg_s1_03_observer_monitor` | pg_monitor y pg_signal_backend a pocg_observer (Supabase lo permitió) |

Verificación de instalación: 11 tablas (todas de pocg_owner), guardia en las 11 (fila + TRUNCATE), T-V13-1/2 y
T-V14-1/2 (diferidos) presentes, 13 funciones. Claves de aviso `pocg_akey(4,2,…)` y `pocg_akey_slot(…)`
**idénticas bit a bit** a las de PostgreSQL 16 local.

## Resultados (`resultados_s1.json`, casos en `10_casos_s1.sql`, generados por `gen_s1.py`)
- **s1-2: 32/32 correctos.** V13 (4), V14 (4, incluido el control diferido), guardia PX001 (10, con y sin bloqueos,
  ranura por rol R-1, seat_base inmutable, DELETE/TRUNCATE, denegación por defecto), privilegios por rol (11),
  inyección alternativa (3). Después: 26 disparadores activos, 0 filas residuales, 0 tablas intrusas.
- **s1-1: INCONCLUSA (30/32)** por un defecto del arnés, no de la PoC: el conector ejecuta toda la llamada en UNA
  transacción (psql local confirma cada sentencia), así que el evento diferido del fixture seguía pendiente.
  V14-2 sí fue rechazado (23514) pero por T-V14-1 en lugar de T-V14-2; I-1 dio 55006 (ALTER TABLE con eventos
  pendientes). Arreglo: `SET CONSTRAINTS ALL IMMEDIATE; SET CONSTRAINTS ALL DEFERRED;` tras el fixture. Se
  reprodujo y se verificó localmente en modo de una sola transacción antes de s1-2.

## Diferencias de Supabase que hay que documentar
1. **Sin superusuario → `session_replication_role = replica` no está disponible** (P-9: 42501 para pocg_inject; en
   local sí estaba concedido). Alternativa probada (I-1, I-3): el propietario `pocg_owner` desactiva el disparador
   permanente concreto, inyecta y lo reactiva, en la misma transacción. Limitación: `ALTER TABLE` toma un bloqueo
   AccessExclusive y exige no tener eventos diferidos pendientes → **solo vale para preparar datos, nunca durante
   carga concurrente**. Las pruebas de S2 que inyectan corrupción deben hacerlo antes de lanzar los trabajadores.
2. **PostgreSQL 17 vs 16**: sin diferencias observadas en S1 (claves, disparadores, mensajes y SQLSTATE iguales).
3. **max_connections = 60** (local más alto): S2 debe dimensionar los trabajadores; las celdas de inanición y la
   mezcla usaban más conexiones en local. Se decidirá al preparar S2, sin reducir iteraciones en silencio.
4. Las funciones no fijan `search_path` (igual que en local): fuera del arnés hay que fijarlo (se vio al consultar).
5. El conector registra la migración en `supabase_migrations` con la misma sesión: el SQL debe terminar en
   `RESET ROLE`.

## Para S2
Los roles son NOLOGIN. S2 necesita LOGIN + contraseña para pocg_app/pocg_fixture/pocg_observer (y conexión directa
o por el pooler en modo sesión: los bloqueos de aviso de transacción no sobreviven a un pooler en modo transacción
si la sesión cambia; hay que comprobarlo). Las contraseñas se guardan como secretos, nunca en el repositorio.
