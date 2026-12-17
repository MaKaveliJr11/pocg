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
| CON-37a-e | E8a estudiante vs C7 / C6 / C8 / B3 / B7; CON-37c segun D-1 **aprobada** (`DEFERRED(pending_enrollment)` / C8 `OK`) | idem (CON-37*) | idem |
| CON-38 | E8a vs F1 (P2) con K1 archivada en el fixture (D-3 **aprobada**: adaptacion del dato para aislar P2) y variante CON-38v | idem + `det.run_38v` | idem |
| CON-39 | E8a vs C3 sobre R4 (clase archivada con inscripcion) | idem (CON-39) | idem |
| CON-40 | E8a duplicada | idem (CON-40) | idem |
| Orden A / B con bloqueo observado | `pg_stat_activity` + `pg_blocking_pids`, paso esperado (`application_name`) | `pocg/db.py::Observer.wait_blocked`, `pocg/det.py` | `observed` en cada registro |
| Carrera libre | arranque simultaneo con retraso 0-5 ms, semillas registradas | `pocg/det.py::run_race_iteration`, `stages.stage_race` | `race.jsonl` |
| Mezcla | 200 clases, 2.000 estudiantes, todas las operaciones, 30 min x 2 semillas | `pocg/mix.py`, `stages.stage_mix` | `mix.jsonl` |
| INT-19 | 20 conjuntos validos + 5 corrupciones (+ V6 y V5 autopruebas) | `pocg/int19.py` | `int19.jsonl` |
| V1 | anonimizadas con inscripciones no removed | `pocg/verify.py` | campo `v` |
| V2 | profesores anonimizados con clases vigentes | idem | idem |
| V3 (tras O-1) | anonimizadas con turnos `reserved` VIGENTES al anonimizar (`expires_at > anonymized_at`, mismo predicado que P2) | idem | idem; diagnostico de vencidos en `v3_split` |
| O-1 frontera | turno que vence justo al anonimizar no es violacion; 1 µs despues si | `pocg/int19.py` (INT-19-O1-frontera) | `int19.jsonl` |
| O-1 datos validos | conjuntos INT-19 con turnos reserved ya vencidos de miembros anonimizados: 0 hallazgos | `pocg/int19.py` (`turn_reserved_expired`) | `int19.jsonl` (`o1_expired_reserved_of_anonymized`) |
| J-expire (contrato O-1) | predicado, idempotencia, instancias concurrentes, frente a TURN_END | `pocg/ops.py::j_expire_*`, `pocg/behaviors.py::run_j_expire` (J-1, J-2, J-3a, J-3b) | `behaviors.jsonl` |
| J-expire en la mezcla | job cada 5 s durante las 2 x 30 min | `pocg/mix.py::jworker` | `mix.jsonl` (`J_EXPIRE|*`) |
| V4 | anonimizadas con estado != removed | idem | idem |
| V5 | resultado coherente con el estado + orden de commit (`pg_xact_commit_timestamp`) | `verify.check_v5`, `det.py` | `commit_ts`, `failures` |
| V6 | conversaciones duplicadas | `verify.py` (validada en esquema auxiliar sin UNIQUE) | `int19.jsonl` |
| C.8 interbloqueo | 40P01 en SQLSTATE y "deadlock detected" en el log | `Agg`, `LogTail` | `server_log_*.txt` |
| Prueba de interbloqueo deliberado | 40P01 provocado, el otro continua | `pocg/deadlock.py`, `docs/DEADLOCK.md` | `deadlock.jsonl`, `server_log_deadlock_test.txt` |
| E.7 mutacion M1 | E8a sin R3 falla CON-37/38 | `stages.stage_mutations` (skip R3) | `mutations.jsonl` |
| E.7 mutacion M2 | E8a sin R4 falla CON-39 | idem (skip R4) | idem |
| E.7 mutacion M3 | orden invertido produce 40P01 | caso INVERTIDO de `deadlock.py` | `deadlock.jsonl` |
| C.8 inanicion E8a / C3 | W = 8, 32, 128; 1.000 intentos; T_max 5 s; 60 s; por mecanismo | `pocg/starvation.py` (pgbench) | `starvation.jsonl` (`durations_s`, `monitor`), `starvation_scripts/` |
| C.9 reapertura (v0.3.1 §3.1) | compuerta por organizacion y bloqueos de aviso frente a C9-7 | `pocg/ops.py` (`MECH`), `--lock-mech`, `scripts/v035.sh` | `results/v035/<mecanismo>_pass<n>/` |
| Esperas y bloqueos en inanicion | muestreo de `pg_stat_activity` cada 100 ms; sonda de latencia de F1 cada 200 ms; turnos/s de la carga | `starvation.CellMonitor` | `starvation.jsonl` (`monitor`) |
| C.8 coste de bloquear N clases | E8a con 1/10/50/200 inscripciones | `pocg/cost.py` | `cost.jsonl` |
| C.8 degradacion de F1 | latencia de F1 con y sin E8a | `pocg/cost.py` | `cost.jsonl` |
| C.9 criterios | veredicto por criterio; C9-3 exige todas las ejecuciones normales completas (O-8) | `pocg/verdict.py` | `verdict.json`, `VERDICT.md` (con procedencia por etapa) |
| C.10 repeticiones | perfiles `smoke` / `full` | `pocg/config.py` | `environment.json` (perfil) |
| C.11 evidencia | entorno, JSONL por iteracion, extractos de log, agregados, huella | `harness.py`, `__main__.py::finalize` | `SHA256SUMS`, `summaries.json` |

## Verificaciones adicionales del protocolo de aviso (2026-12-16 08:05)

| Requisito | Que comprueba | Implementacion | Evidencia |
|---|---|---|---|
| Matriz de cobertura (1) | operaciones que crean/modifican/eliminan P1/P2 -> recurso -> bloqueo obligatorio | `coverage.SPEC`, `docs/COBERTURA_ADVISORY.md` §1 | — |
| Cobertura automatizada (2) | exhaustividad de SPEC; auditoria pg_locks por recurso; omision de cada rango; guardia PX001 en toda escritura | `pocg/coverage.py`, `sql/guard_advisory.sql`, `db.connect(guard=)` | `coverage.jsonl` (COV-*), `VERDICT.md` V-ADV-1 |
| Naturaleza transaccional (3) | COMMIT, ROLLBACK, error, excepcion, subtransaccion, cancelacion, terminacion; prohibicion de bloqueos de sesion | `coverage.tx_tests`, `coverage.static_checks` | `coverage.jsonl` (TX-*), V-ADV-2 |
| Colisiones (4) | clave Python = servidor; espacios de nombres; CON-39-col; CON-37a-col; COL-4 | `coverage.CollisionPool`, `col_*` | `coverage.jsonl` (COL-*, `coverage-col`), V-ADV-3 |
| J-expire (5) | no sobrescribe cierres; idempotente; P2 independiente; recuperacion tras SKIP LOCKED | `behaviors.run_j_expire` (J-1..J-6), `mix.py` (pendientes al parar) | `behaviors.jsonl`, `mix.jsonl` |
| Integridad (6) | evidencia anterior conservada; todo lo formal de v0.3.5 con el mismo commit | `results/v035/_historico/`, `results/full_pass*` | `LEEME.md`, procedencia en `VERDICT.md` |

## Verificaciones posteriores a la bateria formal (pedido 2026-12-16 08:52)

Herramienta: `tools/xaudit_dynamic.py` (codigo del arnes de dfd6c3e sin modificar; instrumentacion externa). Evidencia: `results/v035/posterior/20261216-142059/posterior.json`. Estatica: `tools/xaudit_static.py` → `tools/out/xaudit_static.json`.

| Punto del pedido | Prueba | Resultado | Estado |
|---|---|---|---|
| 1 matriz ↔ codigo | estatica (AST, pgbench, tabla↔rango, 67 escrituras) | 0 discrepancias; R6 compartido (documental) | — |
| 1 | D1: 30 000 ops, 33 combinaciones operacion\|resultado, pg_locks frente a la matriz | 0 discrepancias | PASS |
| 1 | D1b: 5 rutas de rechazo forzadas × 50 | E8a NOT_FOUND 50/50 sin R3 (K-1); el resto 0 | FAIL |
| 1 | inventario: alta de membresia (K-2) | fuera de C.5 | PENDIENTE |
| 2 validez C9-7 | D2a equivalencia E8a / C3 | mismas sentencias, orden y bloqueos | PASS |
| 2 | D2b replay de los scripts pgbench reales | faltan 0, sobran 0 | PASS |
| 2 | D2c pgbench con la guardia activa | 1600 tx, 0 fallos | PASS |
| 2 | D2d coste de la guardia | informativo | INFO |
| 3 claves | V-ADV-3 (formal), D4 (R6 entre tablas) | solo serializacion | PASS |
| 4 temporal | D3-a E8a actual | T-1 reproducido | DEFECTO |
| 4 | D3-b / D3-c parche propuesto | ANONYMIZED, V3=0 / DEFERRED | PASS (variante de herramienta) |
| 4 | D3-d C6 actual | T-2 reproducido | DEFECTO |
| mezcla | D5 / D5b recuento de pendientes | con now(): 196/200 y 3/200; con el instante de J: 0/200 y 0/200 | A-2 reproducido |
| mezcla `rows` | analisis de ticks | corrupciones de INT-19 heredadas | A-1 confirmado |


## v0.3.6

| Hallazgo | Decisión | Código | Prueba | Evidencia |
|---|---|---|---|---|
| K-1 | DECISIONES_v036 §1 | `ops.Op.L` (por parámetro) | kscen K1-NF, MUT-K1, D1b | `advisory_pass{1,2}/kscen.jsonl`, `posterior/*/posterior.json` |
| K-2 | §2 | `ops.M1`, `pocg_akey_slot`, índice `memberships_live_org_user`, V7 | K2-1, K2-1b, K2-2, MUT-K2 ×2, INT-19-V7 | `kscen.jsonl`, `int19.jsonl` |
| T-1..T-3 | §3 | `pocg_clock()`, E8a/C6/F1/UNENROLL | temporal T-* | `temporal.jsonl` |
| Claves 64 bits | §4 | `pocg_akey`, `pocg_alock`, `coverage.key_of` | toda la batería; V-ADV-3 | `coverage.jsonl` |
| A-1 | §5 | `stages.stage_mix`, `stage_int19`, `mix._InvalidHarness` | a1reg | `a1reg*.jsonl` |
| A-2 | §5 | `mix` `j_final_check` | mezcla, D5/D5b | `mix.jsonl`, `posterior.json` |
| Guardia default-deny | §6 | `sql/guard_advisory.sql` | coverage (guardia 111/111), D2c, D6 | `coverage.jsonl`, `posterior.json` |
| C9-1 histórico | — | `verdict.foreign_stages`, `DEPENDS` | `tools/verdict_regress.py` | `results/v036/regress_verdict/` |
