# Matriz de trazabilidad: criterio de C.x / prueba -> implementacion

Todas las rutas son relativas al repositorio. "Evidencia" = archivo que se escribe en `results/<ejecucion>/`.

| Requisito | Que comprueba | Implementacion | Evidencia |
|---|---|---|---|
| C.1 (filas "verificar") | Compatibilidad FOR SHARE / NO KEY UPDATE / KEY SHARE; FK = KEY SHARE; relectura READ COMMITTED; 55P03 | `pocg/behaviors.py` | `behaviors.jsonl` |
| C.2 entorno | version, parametros SHOW, log_lock_waits, deadlock_timeout, track_commit_timestamp, conexiones directas | `scripts/pg_start.sh`, `pocg/harness.py::environment` | `environment.json` |
| C.3 esquema | tablas minimas con FK reales | `sql/schema.sql` (+ D-2, D-5) | hash en `environment.json` |
| C.4 datos | org A, P1, PM, S1-S3, K1-K3, T1; ajustes por escenario; ids nuevos por iteracion | `pocg/fixtures.py`, `pocg/scenarios.py` (setups) | campos del JSONL |
| C.5 operaciones | E8a estudiante/profesor, C1, C3, C4, C6, C7, C8, B3, B7, F1 con su secuencia de bloqueos | `pocg/ops.py` | `locks` por operacion en cada registro |
| C.6 CON-36a/b/c | E8a profesor vs C4 / C1 / C3, ordenes A y B | `pocg/scenarios.py` (CON-36*), `pocg/det.py` | `deterministic.jsonl`, `race.jsonl` |
| CON-37a-e | E8a estudiante vs C7 / C6 / C8 / B3 / B7 | idem (CON-37*) | idem |
| CON-38 | E8a vs F1 (P2) y variante CON-38v (turno que termina sin R1-R7) | idem + `det.run_38v` | idem |
| CON-39 | E8a vs C3 sobre R4 (clase archivada con inscripcion) | idem (CON-39) | idem |
| CON-40 | E8a duplicada | idem (CON-40) | idem |
| Orden A / B con bloqueo observado | `pg_stat_activity` + `pg_blocking_pids`, paso esperado (`application_name`) | `pocg/db.py::Observer.wait_blocked`, `pocg/det.py` | `observed` en cada registro |
| Carrera libre | arranque simultaneo con retraso 0-5 ms, semillas registradas | `pocg/det.py::run_race_iteration`, `stages.stage_race` | `race.jsonl` |
| Mezcla | 200 clases, 2.000 estudiantes, todas las operaciones, 30 min x 2 semillas | `pocg/mix.py`, `stages.stage_mix` | `mix.jsonl` |
| INT-19 | 20 conjuntos validos + 5 corrupciones (+ V6 y V5 autopruebas) | `pocg/int19.py` | `int19.jsonl` |
| V1 | anonimizadas con inscripciones no removed | `pocg/verify.py` | campo `v` |
| V2 | profesores anonimizados con clases vigentes | idem | idem |
| V3 | anonimizadas con turnos reservados | idem | idem |
| V4 | anonimizadas con estado != removed | idem | idem |
| V5 | resultado coherente con el estado + orden de commit (`pg_xact_commit_timestamp`) | `verify.check_v5`, `det.py` | `commit_ts`, `failures` |
| V6 | conversaciones duplicadas | `verify.py` (validada en esquema auxiliar sin UNIQUE) | `int19.jsonl` |
| C.8 interbloqueo | 40P01 en SQLSTATE y "deadlock detected" en el log | `Agg`, `LogTail` | `server_log_*.txt` |
| Prueba de interbloqueo deliberado | 40P01 provocado, el otro continua | `pocg/deadlock.py`, `docs/DEADLOCK.md` | `deadlock.jsonl`, `server_log_deadlock_test.txt` |
| E.7 mutacion M1 | E8a sin R3 falla CON-37/38 | `stages.stage_mutations` (skip R3) | `mutations.jsonl` |
| E.7 mutacion M2 | E8a sin R4 falla CON-39 | idem (skip R4) | idem |
| E.7 mutacion M3 | orden invertido produce 40P01 | caso INVERTIDO de `deadlock.py` | `deadlock.jsonl` |
| C.8 inanicion E8a / C3 | W = 8, 32, 128; 1.000 intentos; T_max 5 s; 60 s | `pocg/starvation.py` (pgbench) | `starvation.jsonl`, `starvation_scripts/` |
| C.8 coste de bloquear N clases | E8a con 1/10/50/200 inscripciones | `pocg/cost.py` | `cost.jsonl` |
| C.8 degradacion de F1 | latencia de F1 con y sin E8a | `pocg/cost.py` | `cost.jsonl` |
| C.9 criterios | veredicto por criterio | `pocg/verdict.py` | `verdict.json`, `VERDICT.md` |
| C.10 repeticiones | perfiles `smoke` / `full` | `pocg/config.py` | `environment.json` (perfil) |
| C.11 evidencia | entorno, JSONL por iteracion, extractos de log, agregados, huella | `harness.py`, `__main__.py::finalize` | `SHA256SUMS`, `summaries.json` |
