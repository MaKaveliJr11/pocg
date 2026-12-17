# Informe final PoC-G v0.3.6: auditoría de hallazgos, correcciones y batería formal

**Ámbito:** PostgreSQL 16.15 **local**, mecanismo `advisory` con claves de 64 bits. **No** es una validación de Supabase,
RLS, Edge Functions, roles sin superusuario, el pooler ni producción.

| | |
|---|---|
| Commit de las correcciones (código probado) | `a7daefa403f83107e81b163e9246c5e1193fb62e` |
| Árbol en todas las ejecuciones formales | limpio (`git_dirty=false`) |
| Hashes | `source_tree_sha256 4144d503…`, `schema_sha256 78738a01…` |
| Pasada 1 | semilla 1001; mezcla 1001 y 1002 |
| Pasada 2 | semilla 2002; mezcla 2002 y 2003 |
| Evidencia histórica de v0.3.5 | `results/v035/` y `docs/INFORME_v035.md`, sin tocar. Ningún resultado de v0.3.5 se usa aquí |

Comandos (`scripts/v036.sh`):

```
A: ./run.sh full --pass 1 --lock-mech advisory --out results/v036/advisory_pass1 --stages behaviors coverage deadlock mutations deterministic kscen temporal int19 a1reg race starvation cost
B: ./run.sh full --pass 1 --lock-mech advisory --out results/v036/advisory_pass1 --stages mix
C: (como A con --pass 2 --out results/v036/advisory_pass2)
D: (como B con --pass 2 --out results/v036/advisory_pass2)
consolidado: .venv/bin/python tools/v036_report.py      -> results/v036/VERDICT.md, comparison.json
posterior:   .venv/bin/python tools/xaudit_dynamic.py --n-ops 30000 --seed 1001 --scripts results/v036/advisory_pass1/starvation_scripts
             .venv/bin/python tools/xaudit_static.py
regresión del veredicto: .venv/bin/python tools/verdict_regress.py
```

Logs: `results/v036/block{A,B,C,D}.log`, `posterior_{dynamic,static}.log`. Cada pasada tiene `VERDICT.md`, `verdict.json`,
`summaries.json`, los `*.jsonl` por etapa, `server_log_*.txt`, `environment.json` y `SHA256SUMS`.

## 1. Incidencias durante la batería

1. **Mezcla de la pasada 2 interrumpida por un reinicio del contenedor.**
   - Se cortó a los ~70 s de la ejecución 0 (ops=42 000, V1–V7=0, sin SQLSTATE, sin registro final).
   - Se apartó **sin usarla** en `results/v036/abortadas/pass2_mix_20261216T1819/` (con `NOTA.md`) y queda clasificada como
     INCONCLUSIVE por interrupción externa.
   - El bloque D se repitió completo desde cero, con el mismo commit y las mismas semillas.
2. **Cambio de máquina anfitriona entre los bloques C y D.**
   - Por el reinicio, el núcleo pasó de `6.18.44-fc-v2641` (bloques A, B y C) a `fc-v2771` (bloque D y auditoría posterior).
   - No cambiaron PostgreSQL, la configuración, el commit ni los hashes de código y esquema.
   - El rendimiento sí varía:
     - la mezcla de la pasada 2 hizo ~1,6 veces más operaciones (1,30 M frente a 0,81 M por ejecución);
     - el coste de la pasada 2, medido en el bloque C antes del reinicio, ya era ~25 % menor.
   - Ningún umbral depende del rendimiento absoluto, pero **los tiempos de las dos pasadas no son comparables entre sí**.
   - `environment.json` de cada pasada refleja el **último** bloque ejecutado en ella. El del bloque C no se conservó
     aparte: queda su cabecera en `blockC.log`. Es una limitación del registro.

## 2. Estado por criterio

Regla: APROBADO (local) solo si las dos pasadas lo aprueban. Estados de prueba: PASS / FAIL / INCONCLUSIVE / INVALID_HARNESS.
Para que una etapa cuente debe venir de `a7daefa` con el árbol limpio; si no, sus criterios pasan a INCONCLUSO.

| Criterio | Qué exige | Qué se ejecutó (por pasada) | Pasada 1 | Pasada 2 | **Consolidado** |
|---|---|---|---|---|---|
| C9-1 | 0 violaciones de V1–V6 (y V7) en CON-36..40, ambos órdenes y carrera libre | 22 combinaciones × 200 deterministas; 11 escenarios × 10 000 en carrera (110 000) | APROBADO | APROBADO | **APROBADO (local)** |
| C9-2 | Bloqueo esperado observado en el 100 % de deterministas | Observación en `pg_locks` por iteración | 4400/4400 | 4400/4400 | **APROBADO (local)** |
| C9-3 | 0 interbloqueos en ejecuciones normales | SQLSTATE 40P01 y log del servidor en las ventanas de todas las etapas normales, mezcla incluida | 0 | 0 | **APROBADO (local)** |
| C9-4 | 0 errores 55P03 en deterministas | SQLSTATE por iteración | 0 | 0 | **APROBADO (local)** |
| C9-5 | Resultados = tabla C.6 | Comparación por orden | 0 discrepancias | 0 discrepancias | **APROBADO (local)** |
| C9-6 | INT-19 detecta 5/5 corrupciones y 0 hallazgos con datos válidos | 20 conjuntos válidos, 5 corrupciones, 4 comprobaciones extra (V7 incluida) | 5/5, 20/20 | 5/5, 20/20 | **APROBADO (local)** |
| C9-7 | E8a y C3: ≥ 99,9 % < T_max (5 s) y ninguno sin completar en 60 s | 6 celdas (W = 8, 32, 128) × 1000 intentos con pgbench | 6/6 al 100 %; máx 0,36 s | 6/6 al 100 %; máx 0,20 s | **APROBADO (local)** |
| Mezcla C.10 | 2 × 30 min sin violaciones ni SQLSTATE inesperados; J-expire al día (A-2); precondición A-1 | 2 ejecuciones por pasada con truncado previo y posterior y precondición comprobada | 2 PASS | 2 PASS | **APROBADO (local)** |
| V-ADV-1 | Cobertura: auditoría `pg_locks`, omisiones, guardia | 51 auditorías; 150 mutaciones de omisión; 111 escrituras prohibidas; escaneo de EXCEPTION/SAVEPOINT | 51/51, 150/150, 111/111 | igual | **APROBADO (local)** |
| V-ADV-2 | Liberación transaccional | 9 casos TX con claves de 64 bits | 9/9 | 9/9 | **APROBADO (local)** |
| V-ADV-3 | Colisiones sin pérdida de exclusión ni interbloqueo | CON-39-col y CON-37a-col (A/B × 200, carrera × 1000), COL-4 × 1000, en esquema auxiliar con hash truncado a 20 bits | PASS | PASS | **APROBADO (local)** |
| V-K1 | K-1: NOT_FOUND bloquea por parámetro | K1-NF A/B × 200, carrera × 10 000; mutación MUT-K1 × 20 | PASS; mutación detectada | igual | **APROBADO (local)** |
| V-K2 | K-2: alta y reactivación serializadas con E8a y entre sí | K2-1, K2-1b, K2-2 A/B × 200 y carrera × 10 000; 2 mutaciones × 20 | PASS; 2/2 detectadas | igual | **APROBADO (local)** |
| V-T | T-1..T-3: instante efectivo tras el último bloqueo | T-P2-1, T-P2-2, T-P2-3 (3 variantes de frontera), T-C6-1, T-F1-1, × 200 con espera observada | 5 × 200/200 | 5 × 200/200 | **APROBADO (local)** |
| V-A1 | A-1: aislamiento de la mezcla | A1-R1 int19→mix; A1-R2 corrupciones dejadas; A1-R3 control negativo → INVALID_HARNESS; A1-R4 CLI con `race` reutilizada | 4/4 | 4/4 | **APROBADO (local)** |
| Validez del arnés | C.1, interbloqueo deliberado, mutaciones E8a sin R3/R4 | 17 comportamientos; 20 interbloqueos provocados (20/20 con 40P01 y en el log); mutaciones detectadas | OK | OK | **OK** |

Detalle de la mezcla:

| Pasada | Semilla | Operaciones | V1–V7 | Turnos expirados por J / pasadas | A-2: pendientes con `expires_at <= t_ref` | Vencidos después de `t_ref` (registro, no fallo) |
|---|---|---|---|---|---|---|
| 1 | 1001 | 812 345 | 0 | 37 684 / 356 | 0 | 1 |
| 1 | 1002 | 817 684 | 0 | 37 705 / 356 | 0 | 0 |
| 2 | 2002 | 1 295 906 | 0 | 59 994 / 355 | 0 | 1 |
| 2 | 2003 | 1 325 189 | 0 | 60 637 / 355 | 0 | 5 |

En las cuatro ejecuciones, la precondición A-1 se cumplió (0 filas antes de sembrar y V limpio después) y no hubo SQLSTATE.

**Veredicto consolidado de `advisory`:** todos los criterios obligatorios de C.9 y los adicionales V-ADV, V-K, V-T y V-A1
quedan **APROBADOS en PostgreSQL 16 local** en dos pasadas independientes. No hay ningún FAIL, INCONCLUSIVE ni
INVALID_HARNESS en la evidencia formal.

**Qué significa:** la fase local de PoC-G para el mecanismo `advisory` está superada. **No** significa que PoC-G esté
aprobada para producción ni en Supabase. `rows` y `gate` siguen RECHAZADOS (v0.3.5, C9-7) y no se han vuelto a ejecutar.

## 3. Hallazgos de v0.3.5: qué se corrigió y cómo se comprobó

| Hallazgo | Corrección (detalle en `DECISIONES_v036.md`) | Prueba que lo demuestra | Estado |
|---|---|---|---|
| K-1 | Opción A: todo paso «por id» bloquea el parámetro, exista o no la fila | K1-NF A/B y carrera; MUT-K1 restaura el defecto y se detecta; D1b recorre las 9 rutas de E8a | Resuelto en local |
| K-2 | Operación M1: ranura R3 sub 0 (org, usuario), índice único parcial de membresías vivas, invariante V7; anonimizar es terminal | K2-1, K2-1b, K2-2; MUT-K2 sin ranura y reactivación de anonimizada detectadas; guardia en INSERT de `memberships` | Resuelto en el modelo. A2 y B5 sin operación propia (§5) |
| T-1/T-2/T-3 | `pocg_clock()` tomado después del último bloqueo en E8a, C6, F1 y UNENROLL; frontera: vigente si `expires_at > t` | T-P2-1/2/3, T-C6-1, T-F1-1 | Resuelto en local |
| A-1 | `stage_mix` trunca antes y después; precondición; INT-19 limpia en `finally`; precondición rota → INVALID_HARNESS | A1-R1..R4 | Resuelto |
| A-2 | Criterio por `t_ref` de la última pasada de J, con registro por turno | D5/D5b: criterio antiguo 138 y 3 rondas con falsos pendientes; criterio nuevo 0 | Resuelto. **Las mezclas de v0.3.5 no se declaran aprobadas retrospectivamente** |
| C9-1 histórico de `rows` | El veredicto marca INCONCLUSO toda etapa de otro commit o de un árbol sucio | `tools/verdict_regress.py`: `rows_pass1/2` C9-1 pasa de «APROBADO (local)» a INCONCLUSO (`race` venía de 293f2f7) | Corregido. `rows` sigue RECHAZADO globalmente |
| Claves de 32 bits | Migración a 64 bits `((rango<<3)|sub)<<56 | hash56`, con orden numérico = orden global | Todas las pruebas se repitieron con las claves nuevas; no se reutiliza ningún resultado de 32 bits | Adoptado (comparación en `DECISIONES_v036.md` §4) |

Problemas adicionales encontrados y resueltos:
- La guardia de v0.3.5 permitía UPDATE de `conversations` y no tenía reglas para INSERT de `memberships`, `invitations` y
  `class_join_codes`. Ahora deniega por defecto; ver `AUDITORIA_COBERTURA_v036.md` §2.
- El criterio A-2 antiguo también afectaba a las verificaciones posteriores de v0.3.5 (D5), no solo a la mezcla.

## 4. Auditoría de cobertura

Ver `docs/AUDITORIA_COBERTURA_v036.md`. En resumen:
- D1, D1b (42 rutas del AST), D2 y D6 (registro de escrituras por disparador de catálogo, independiente de SPEC, con
  control negativo detectado): PASS.
- Auditoría estática: 81 escrituras clasificadas, 0 discrepancias.

## 5. Limitaciones que todavía impiden validar producción

1. **Supabase no se ha probado.** Faltan la conexión directa y el pooler en modo transacción, roles sin superusuario, y la
   versión y los parámetros reales.
2. **Sin RLS, SECURITY DEFINER ni privilegios**: el rol de prueba lo puede todo (PoC-D).
3. **Las operaciones son modelos simplificados en Python + SQL de prueba, no las funciones de producción.**
   - B3 y C6 modelan solo la ruta «la membresía ya existe»; la creación la modela M1.
   - A2, B5 y A4 no son operaciones propias: sus inserciones se simulan con una conexión auxiliar sin guardia.
   - PoC-G debe repetirse con las funciones reales.
4. **La guardia es una herramienta de prueba.**
   - Solo actúa con `pocg.guard=on`; no cubre DDL ni `session_replication_role=replica`.
   - Comprueba que el bloqueo existe al escribir, no el orden «bloquear antes de leer».
   - Fuera del arnés, las escrituras manuales y las migraciones no toman bloqueos de aviso.
5. **Bloqueos dentro de bloques EXCEPTION**: se liberan al deshacerse la subtransacción (TX-5). Las funciones reales deben
   tomarlos fuera; hay que comprobarlo con revisión estática del código real.
6. **Colisiones**: probadas con el hash truncado a 20 bits en un esquema auxiliar. Con 56 bits reales, la probabilidad
   práctica de colisión es despreciable, pero no se ha observado ninguna colisión «natural».
7. **Una aprobación acota, no demuestra.**
   - 200 repeticiones deterministas detectan, con un 95 % de probabilidad, defectos que aparecen al menos en el 1,5 % de
     las ejecuciones.
   - 10 000 repeticiones en carrera libre detectan los que aparecen al menos en el 0,03 %.
8. **T_max = 5 s es provisional** [PENDIENTE]. El umbral aceptable de latencia de F1 con cola FIFO también está [PENDIENTE].
9. **Instancia de prueba**:
   - `fsync`, `synchronous_commit` y `full_page_writes` están desactivados;
   - la máquina tiene 2 CPU, compartidas por el servidor, el arnés y pgbench;
   - el volumen es pequeño, sin autovacuum ni multixacts a escala;
   - la máquina anfitriona cambió durante la batería (§1).
   Los tiempos no son de producción.
10. **Fuera de alcance**: presupuesto (R12), proveedor, orquestador/Δ y streaming (PoC-F y siguientes).
11. **Decisiones abiertas de C.4** (`DESVIACIONES.md`): si el cierre de un turno vencido aún `reserved` debe rechazarse, y
    cómo lo trata el presupuesto.
12. **La firma de la ejecución** queda pendiente de revisión por la persona responsable (`environment.json`, `executed_by`).
