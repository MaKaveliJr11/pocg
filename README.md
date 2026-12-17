# PoC-G: pruebas de concurrencia de E8a (anonimizacion) en PostgreSQL

Repositorio de pruebas **aislado**. Implementa C.1-C.11 del documento "Cierre de v0.3.4 y plan de la prueba de concepto PoC-G".
No contiene aplicacion web, backend de produccion, migraciones definitivas, funciones SQL de produccion, integracion con OpenAI,
RLS ni orquestador. Las operaciones de `pocg/ops.py` son SQL de **prueba** con la secuencia de bloqueos de C.5.

> **Importante.** Esto prueba PostgreSQL **local**. No valida Supabase (pooler, roles, version, parametros): eso es la fase 2.
> PoC-G solo puede darse por aprobada cuando `full` (todas las repeticiones, 2 pasadas con semillas distintas) se haya ejecutado
> y `VERDICT.md` lo diga. El perfil `smoke` es una muestra y **nunca** produce una aprobacion.

## Requisitos
- Linux con PostgreSQL 16 (servidor y `pgbench`; en Ubuntu: `postgresql-16`), Python >= 3.11, `bash`.
- Si se ejecuta como root, `scripts/pg_start.sh` usa el usuario del SO `postgres` (`runuser`).
- Dependencias Python fijadas en `requirements.txt` (`psycopg==3.2.3`, `psycopg-binary==3.2.3`); `run.sh` crea `.venv` si no existe.
- Dos CPU y 4 GB bastan; el perfil `full` tarda horas (ver "Tiempos").

## Estructura
```
sql/schema.sql            esquema minimo (C.3)
scripts/pg_start.sh       arranca la instancia local reproducible (puerto 54329, parametros de C.2)
scripts/pg_stop.sh        la detiene;  scripts/pg_reset.sh la borra
pocg/config.py            perfiles smoke / full, T_max, tiempos
pocg/db.py                sesiones independientes, observador (pg_stat_activity, pg_blocking_pids, pg_locks)
pocg/ops.py               E8a, C1, C3, C4, C6, C7, C8, B3, B7, F1 (+ auxiliares de la mezcla)
pocg/fixtures.py          datos de C.4 (ids nuevos por iteracion)
pocg/scenarios.py         CON-36a/b/c, CON-37a-e, CON-38, CON-39, CON-40: resultados y bloqueos esperados
pocg/det.py               orden A/B con barreras por observacion de bloqueos; carrera libre; CON-38v
pocg/verify.py            V1-V6 y V5
pocg/deadlock.py          prueba de interbloqueo deliberado (+ control)
pocg/behaviors.py         confirmaciones de C.1
pocg/int19.py             INT-19
pocg/mix.py               mezcla de operaciones
pocg/starvation.py        inanicion de E8a y C3 (carga con pgbench)
pocg/cost.py              coste de bloquear N clases; degradacion de F1
pocg/stages.py            etapas y mutaciones;  pocg/verdict.py veredicto C.9
docs/                     TRAZABILIDAD, DESVIACIONES, RIESGOS, DEADLOCK
results/                  evidencia por ejecucion
```

## Ejecutar (una orden)
```bash
./run.sh smoke              # muestra reducida, minutos
./run.sh full               # TODAS las repeticiones de C.10, dos pasadas con semillas 1001 y 2002
```
`run.sh` arranca PostgreSQL local, crea un esquema aislado por ejecucion (se borra al terminar; `--keep-schema` lo conserva)
y escribe `results/<perfil>_pass<n>_<fecha>/` (o `--out DIR`).
Opciones utiles: `--pass 1|2`, `--seed N`, `--stages behaviors deadlock mutations deterministic int19 race mix starvation cost`,
`--force` (repetir etapas ya hechas en `--out`). Los resumenes de etapa se acumulan en `summaries.json`, de modo que `full` se puede repartir en varias
invocaciones sobre el mismo `--out` y se reanuda sin repetir etapas terminadas.
```bash
.venv/bin/python -m pocg report results/full_pass1_* results/full_pass2_*    # combina pasadas
```

### Mecanismo de bloqueo (v0.3.5, reapertura de C9-7)
`--lock-mech rows|gate|advisory` (por defecto `rows`, el aprobado en v0.3.4). `gate` = compuerta unica por organizacion;
`advisory` = bloqueos de aviso compartidos/exclusivos por recurso (v0.3.1 §3.1). Cada carpeta de resultados guarda un solo mecanismo
(el arnes se niega a mezclar). La ejecucion formal de v0.3.5 esta en `scripts/v035.sh` (bloques A-F, cada uno < 2 h) y escribe
`results/v035/<mecanismo>_pass<n>/`. `--reuse-from DIR --reuse-stages race` conserva una etapa de otra ejecucion con su
procedencia registrada (solo si el mecanismo coincide). Ver `docs/MECANISMOS.md` y `docs/RESOLUCION_v035.md`.

## Perfiles
| | smoke | full (C.10) |
|---|---|---|
| Deterministas | 10 por escenario y orden | 200 por escenario y orden = 4.400 (+ CON-38v suplementaria) |
| Carrera libre | 100 por escenario | 10.000 por escenario = 110.000 |
| Mezcla | 2 x 20 s | 2 x 30 min, semillas distintas |
| Inanicion | 20 intentos por celda | 1.000 por operacion y por W (8, 32, 128) = 6.000 |
| INT-19 | 5 corrupciones + 20 conjuntos | igual |
| Mutaciones | 5 por escenario y orden | 20 |
| Pasadas | 1 | 2 con semillas distintas |
Ningun perfil reduce en silencio: `smoke` se declara no concluyente en `VERDICT.md`. La unica parada anticipada existente (inanicion, cuando el rechazo ya es inevitable) queda registrada como `early_stop` con intentos ejecutados y planificados (ver `docs/DESVIACIONES.md`, O-5).

## Como se controla la concurrencia (sin pausas arbitrarias)
1. Cada sesion (T1, T2) es una conexion directa independiente con su propio hilo; se ejecutan pasos uno a uno.
2. El "retenedor" ejecuta hasta su ultimo bloqueo y se detiene. La otra sesion lanza su paso bloqueante y el arnes **observa**
   `pg_stat_activity.wait_event_type = 'Lock'` y `pg_blocking_pids(pid)` hasta ver que esta bloqueada por el retenedor, **en el paso esperado**
   (`application_name = '<Op>:R<n>'`). Solo entonces libera al retenedor. Si no se observa en 5 s (o la operacion termina sin bloquear, o espera en otro paso) es un fallo "bloqueo esperado ausente".
3. Unicas esperas temporizadas: el intervalo de sondeo del observador (1 ms), el retraso aleatorio 0-5 ms de la carrera libre (parte del diseno) y el sondeo cada 2 s de las lecturas F7 en la carga de inanicion.

## Clasificacion
`PASS` / `FAIL` / `INCONCLUSIVE`. Un error del propio arnes (timeout del arnes, conexion perdida, reset fallido, orden no conseguido) es `INCONCLUSIVE` y nunca cuenta como aprobacion. Un 40P01, un 55P03 en deterministas, un resultado distinto del esperado o una violacion de V1-V6 son `FAIL`.
Criterios de C.9 en `pocg/verdict.py`. Pruebas de validez del arnes: confirmaciones de C.1, interbloqueo deliberado (debe detectar el 40P01, control sin 40P01) y mutaciones (E8a sin R3 / sin R4 deben fallar); si alguna no se cumple, el veredicto es "ARNES INVALIDO".

## Evidencia (C.11)
`environment.json` (SELECT version(), SO, SHOW de parametros, hash del esquema, hash del arnes, semillas, fecha, ejecutor), un `*.jsonl` por etapa con una linea por iteracion
(pids, instantes monotonicos, bloqueo observado y pids bloqueantes, instantanea de pg_stat_activity y pg_locks, SQLSTATE, resultados de T1/T2, V1-V6, marcas de commit),
`server_log_*.txt` (interbloqueos y esperas de bloqueo), `summaries.json` (agregados: conteos, p50/p99/max), `verdict.json` / `VERDICT.md` y `SHA256SUMS`.

## Documentos
`docs/TRAZABILIDAD.md` (CON-36..40, INT-19, V1-V6 -> archivos), `docs/DESVIACIONES.md` (decisiones y su estado), `docs/RIESGOS.md`, `docs/DEADLOCK.md`,
`docs/RESOLUCION_v035.md` (O-1, D-1..D-3, C9-3), `docs/MECANISMOS.md` (compuerta frente a bloqueos de aviso), `INFORME_v035.md` (resultados).

### v0.3.6 (correcciones K-1, K-2, T-1..T-3, A-1, A-2, claves de 64 bits, guardia default-deny)

- Batería formal: `scripts/v036.sh A|B|C|D`, solo `advisory`, dos pasadas (semillas 1001 y 2002), en `results/v036/`.
  Consolidado con `tools/v036_report.py`.
- Verificaciones posteriores, que no forman parte de la batería: `tools/xaudit_dynamic.py`, `tools/xaudit_static.py` y
  `tools/verdict_regress.py`.
- Documentos: `docs/DECISIONES_v036.md` (decisiones), `docs/AUDITORIA_COBERTURA_v036.md` y `docs/INFORME_v036.md`
  (veredicto por criterio y limitaciones).
- Resultado: todos los criterios aprobados en PostgreSQL 16 **local** con `advisory`. No valida Supabase ni producción.

### v0.3.7 (correccion de los hallazgos de la auditoria independiente)

Reinscripcion tras UNENROLL, relaciones entre entidades (multi-tenant), M1 (rol/estado/perfil), TURN_END con turnos vencidos (regla de
F5), contador de la mezcla por unidades y consolidado endurecido. Detalle: `docs/DECISIONES_v037.md`. Bateria: `scripts/v037.sh A|B|C|D`
(`results/v037/`); consolidado: `tools/v036_report.py results/v037 --expect-commit <sha>`; pruebas del consolidado:
`tools/test_v036_report.py`. La evidencia de v0.3.6 (`results/v036/`) queda como historica.
Resultado (commit `9f20376`, 2 pasadas): consolidado **APROBADO (local)** en PostgreSQL 16 local; no valida Supabase ni produccion.
Informe final: `docs/INFORME_v037.md`.
