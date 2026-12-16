# Informe final PoC-G v0.3.5 — batería formal del commit dfd6c3e

_PostgreSQL 16.15 **local** (Ubuntu, puerto 54329; `fsync=off`, `synchronous_commit=off`, `full_page_writes=off` para
acelerar la batería: no afecta a la semántica de bloqueos ni de visibilidad, pero **no** prueba durabilidad ante caídas ni
representa latencias de producción). **Estos resultados no validan Supabase, RLS, Edge Functions, PgBouncer/Supavisor
ni el entorno de producción.**_

**Veredicto global: PoC-G NO está aprobada.** Ningún mecanismo tiene todos los criterios obligatorios aprobados, y las
verificaciones posteriores encontraron defectos que se reportan aquí, sin corregir y sin mezclar con la evidencia formal.

---

## 1. Qué cuenta como evidencia

| Clase | Dónde | Commit | ¿Cuenta para el veredicto? |
|---|---|---|---|
| **Formal completa** | `results/v035/{gate,advisory,rows}_pass{1,2}/` (logs `results/v035/block{A..F}.log`) | dfd6c3e, árbol limpio (`git_dirty=false`), hash del arnés `75c88f4b97…` en **todas** las etapas | **Sí** |
| Reutilizada (solo `rows`, etapa `race`) | `results/full_pass{1,2}` → `results/v035/rows_pass{1,2}/reused_race.jsonl` | **293f2f7** (v0.3.4) | **No**, para la tabla estricta de dfd6c3e (ver §3, nota R) |
| Histórica / interrumpida | `results/v035/_historico/pre_cobertura_c8c7fa1/` (gate ×2 y advisory pasada 1 interrumpida), `results/_superseded/` | c8c7fa1 y anteriores | No |
| Verificaciones posteriores | `results/v035/posterior/20261216-142059/posterior.json` (log `results/v035/posterior_run.log`) | herramienta `tools/xaudit_dynamic.py` sobre el código **sin modificar** de dfd6c3e | Sí, para los puntos 1–4 del pedido; **no** forman parte de la batería C.9 |
| Desarrollo / humo / reducidas | `results/v035/posterior/_dev/` y las ejecuciones de humo previas (borradas) | — | **No**; no sustituyen a nada |

Parámetros (perfil `full`, sin reducir): det 200 por orden, carrera 10 000, mezcla 2 × 1800 s con 16 workers + J-expire
cada 5 s, inanición 1000 intentos × W ∈ {8, 32, 128}, T_max = 5 s, límite 60 s (timeout del intento 65 s), INT-19 20
conjuntos válidos, mutaciones 20, coste 50, F1 latencia 500, cobertura 3 rep., colisiones det 200 / carrera 1000 /
interbloqueo 1000, J-4 1000. Semillas: pasada 1 = **1001** (mezcla run0 1001, run1 1002), pasada 2 = **2002** (2002, 2003).

Comandos: `scripts/v035.sh A` … `F`, cada uno con `./run.sh full --pass N --lock-mech M --out results/v035/M_passN --stages …`.
Los bloques A/C ejecutan `behaviors coverage deadlock mutations deterministic int19 race starvation cost`, B/D `mix`, y
E/F `rows` con `--reuse-from results/full_passN --reuse-stages race`. Consolidado: `tools/v035_report.py` →
`results/v035/VERDICT.md` y `comparison.json`.

---

## 2. Tabla de veredicto (solo evidencia formal de dfd6c3e)

Regla de consolidación: APROBADO (local) solo si aprueban **las dos** pasadas; un rechazo da RECHAZADO; inconcluso, no
ejecutado o ausente da INCONCLUSO. Los criterios C.9 no se han modificado. V-ADV-1..3 son criterios **adicionales** de
`advisory` y se muestran aparte.

### 2.1 Criterios C.9 y mezcla (C.10)

| Criterio | `gate` | `rows` | `advisory` |
|---|---|---|---|
| C9-1 invariantes V1–V4, V6 y V5 | NO EJECUTADO | APROBADO (local) en det/conductas; **INCONCLUSO** en la tabla estricta (nota R) | **APROBADO (local)** |
| C9-2 bloqueo esperado observado (4400/4400 por pasada) | NO EJECUTADO | APROBADO (local) | **APROBADO (local)** |
| C9-3 0 interbloqueos en todas las ejecuciones normales | NO EJECUTADO | **INCONCLUSO** (celdas de inanición paradas antes de tiempo; mezcla run0 inválida, nota A-1) | **APROBADO (local)** |
| C9-4 0 × 55P03 en deterministas | NO EJECUTADO | APROBADO (local) | **APROBADO (local)** |
| C9-5 resultado = tabla C.6 (D-1, D-3 aplicadas) | NO EJECUTADO | APROBADO (local) | **APROBADO (local)** |
| C9-6 INT-19 (5/5 corrupciones, 0 falsos positivos) | NO EJECUTADO | APROBADO (local) | **APROBADO (local)** |
| C9-7 inanición E8a y C3, W = 8/32/128 | **RECHAZADO** | **RECHAZADO** | **APROBADO (local)** |
| Mezcla C.10 (2 × 30 min por pasada) | NO EJECUTADO | RECHAZADO (automático); ver A-1 y A-2 | **RECHAZADO** (automático); reclasificable a INCONCLUSO por A-2, **no aprobado** |
| **Global del mecanismo** | RECHAZADO | RECHAZADO | **NO APROBADO** (mezcla) |

`gate`: según el plan, solo se ejecutó C9-7 (y el coste). Como lo rechazó, el resto no se ejecutó: es NO EJECUTADO,
no aprobado. El consolidador automático lo muestra como INCONCLUSO.

### 2.2 Criterios adicionales de `advisory` (separados de C.9)

| Criterio | Pasada 1 | Pasada 2 | Evidencia |
|---|---|---|---|
| V-ADV-1 cobertura del protocolo (matriz, auditoría pg_locks, omisiones, guardia PX001) | APROBADO (local) | APROBADO (local) | 45/45 auditorías, 129/129 omisiones detectadas, 87/87 casos de guardia; `coverage.jsonl` |
| V-ADV-2 bloqueos transaccionales (COMMIT, ROLLBACK, error, excepción, cancelación, terminación) | APROBADO (local) | APROBADO (local) | 9/9. **Limitación:** un bloqueo tomado dentro de un SAVEPOINT / bloque `EXCEPTION` que se deshace **se libera**; las funciones reales deben tomar los bloqueos fuera de esos bloques |
| V-ADV-3 colisiones de clave | APROBADO (local) | APROBADO (local) | CON-39-col y CON-37a-col: A 200, B 200, carrera 1000, todo PASS; COL-4: 1000 rep., 0 interbloqueos |

### 2.3 Puntos 1–4 del pedido de las 08:52 (verificaciones posteriores)

| Punto | Estado | Resumen |
|---|---|---|
| 1 Auditoría cruzada matriz ↔ código | **NO APROBADO** | Estática: 0 discrepancias. D1 (30 000 ops, todas las rutas de la mezcla): 0. **D1b: 1 discrepancia** (E8a NOT_FOUND). Además, una ruta de escritura fuera del inventario (alta de membresía) (§5) |
| 2 Validez de la medición de C9-7 | **APROBADO (local)** | Mismas sentencias, el mismo orden y los mismos bloqueos en modo de medición y en modo funcional; pgbench reproducido con pg_locks; pgbench con la guardia activa: 0 fallos (§6) |
| 3 Espacio de claves | **DOCUMENTADO y verificado** | `docs/CLAVES_ADVISORY.md`. V-ADV-3 y D4 demuestran que una colisión solo serializa. Riesgo abierto: claves de 32 bits (§7) |
| 4 Coherencia temporal de P2 / E8a | **RECHAZADO** | Defecto T-1 reproducido (D3-a); T-2 reproducido en C6 (D3-d); T-3 por inspección. El parche propuesto pasa D3-b/D3-c (§8) |

---

## 3. Notas por criterio

**C9-7 (decisivo).** `advisory`: las 12 celdas (2 pasadas × {E8a, C3} × W) completan 1000/1000 intentos con el 100 %
bajo T_max. Peor máximo: E8a W=128 0,34 s (pasada 1) y C3 W=128 0,27 s. La sonda F1 tiene p99 ≤ 0,39 s. Esperas
muestreadas de la sesión medida: `Lock:advisory`. `gate` y `rows`: E8a no completa ni un intento en 65 s con ningún W.
C3 falla con W=32/128 (con `rows` pasa con W=8). Las esperas son `Lock:tuple` / `Lock:transactionid`, es decir, la
inanición de FOR SHARE detrás de un escritor en espera. **Evidencia:** `results/v035/*_pass*/starvation.jsonl`,
`starvation_scripts/`, `VERDICT.md` §Inanición.

**C9-3 (`advisory`).** 40P01 = 0 por SQLSTATE y 0 `deadlock detected` en el log del servidor dentro de las ventanas de
todas las etapas normales de las dos pasadas, incluidas las 4 mezclas completas de 30 min. Todas las celdas de inanición
se completaron. Lo que faltaba en v0.3.4 (celdas paradas antes de tiempo) ya no falta con `advisory`.

**Mezcla (`advisory`).** 4 ejecuciones, 3,40 M operaciones, **V1–V6 = 0 en todos los ticks y al final**, 0 × 40P01,
0 × 55P03, 0 resultados inesperados y 0 errores del arnés. Fallan 2 de 4 ejecuciones (p1 run1: 1; p2 run0: 3) por la
comprobación `j_backlog_after_final_run > 0`. Ver A-2.

**Nota R (cruce de commits).** En `rows` la carrera libre (10 000 iteraciones por pasada) se **reutilizó** de 293f2f7,
con la justificación de `docs/RESOLUCION_v035.md`. Como el pedido de las 08:52 prohíbe mezclar commits, en la tabla
estricta la parte "carrera libre" de C9-1 para `rows` no se ejecutó en dfd6c3e, y C9-1 queda **INCONCLUSO**. No cambia
ninguna conclusión: `rows` ya está rechazado por C9-7. `advisory` y `gate` no reutilizan nada.

---

## 4. Defectos encontrados (reportados, NO corregidos en dfd6c3e)

| Id | Tipo | Dónde | Evidencia | Efecto en el veredicto |
|---|---|---|---|---|
| **A-1** | Arnés: aislamiento entre etapas | `stage_mix` no trunca antes de la run0; `int19` deja sus corrupciones. Solo afecta a E/F (`rows`), donde `race` reutilizada no limpia | Ticks constantes desde t = 10 s que cuadran 1:1 con INT-19 a–e. Las mezclas `advisory` (invocación aparte) empiezan en V = 0. `docs/DEFECTO_AISLAMIENTO_MEZCLA.md` | La run0 de `rows` (p1 y p2) es ARNÉS INVÁLIDO. No afecta a `advisory` |
| **A-2** | Arnés: carrera en la propia comprobación de pendientes | `mix.py`: el recuento posterior usa un `now()` **posterior** al de la pasada final de J-expire, y los turnos siguen venciendo entre ambos instantes | D5: contando con `now()` quedan pendientes en 196/200 rondas (máx. 7); contando con el instante de J, **0/200**. D5b, a ritmo de mezcla (1 vencimiento / 40 ms): 3/200 (máx. 1) frente a **0/200**. Aparece en `rows` y en `advisory` | Explica de forma plausible los 1–3 pendientes. **No está demostrado** para las ejecuciones concretas (no se registraron sus `expires_at`), así que la mezcla `advisory` pasa de RECHAZADO a, como mucho, INCONCLUSO, **nunca** a APROBADO, sin regresión |
| **T-1** | Producto (E8a) | P2 usa `now()` = inicio de la transacción, **antes** de las esperas de bloqueo | D3-a: el turno vence 0,32 s antes de la comprobación efectiva (P2 usa un `now()` 1,8 s anterior) y E8a devuelve igualmente `DEFERRED(in_flight_turn)` | Conservador (solo puede diferir de más; no viola V3). Rechaza el punto 4. `docs/DEFECTO_TEMPORAL_P2.md` |
| **T-2** | Producto (C6) | La caducidad del código usa `now()` de inicio de transacción | D3-d: se acepta un código ya caducado en el instante efectivo (resultado `OK`) | Dirección **insegura**. Rechaza el punto 4 |
| **T-3** | Producto (F1) | `expires_at = now() + 10 min` se mide desde el inicio de la transacción | Inspección del código | Acorta la vida efectiva del turno en lo que dure la espera |
| **K-1** | Protocolo advisory (matriz ↔ código) | E8a con membresía inexistente: la matriz exige R3 X sobre el id; el código deriva las claves de `SELECT id … WHERE id = M` y **no bloquea nada** | D1b: 50/50 discrepancias en E8a NOT_FOUND; las otras 4 rutas forzadas, 0 | Sin escritura y sin impacto demostrable en P1/P2 (crear una membresía con ese UUID está fuera del inventario C.5), pero rompe la equivalencia exacta exigida en el punto 1 |
| **K-2** | Inventario | Alta de membresía en la organización (en el arnés: `NEWSTU`/`NEWTEA` de la mezcla) escribe `memberships` sin bloqueos de aviso y no está en C.5 | Inventario estático de escrituras (`tools/out/xaudit_static.json`); la guardia no la bloquea porque solo restringe UPDATE de memberships | Hay que decidir si es una operación del producto y añadirla a la matriz (R1 C y R3 X sobre el id nuevo) |

---

## 5. Punto 1: auditoría cruzada matriz ↔ código

- **Estática** (`tools/xaudit_static.py` → `tools/out/xaudit_static.json`):
  - la secuencia AST de `L()` de cada operación coincide con SPEC;
  - los scripts pgbench coinciden con SPEC;
  - la correspondencia tabla ↔ rango es coherente;
  - las 67 escrituras del código están clasificadas.
  - Hallazgo documental ya corregido: R6 es un espacio **compartido** por `invitations` y `class_join_codes`.
- **Dinámica D1**: 30 000 operaciones secuenciales con los selectores reales de la mezcla. En cada COMMIT se compara
  `pg_locks` con la matriz resuelta sobre el estado previo, mirando tanto los bloqueos que faltan como los que sobran.
  33 combinaciones operación|resultado, incluidas las rutas auxiliares ARCHIVE, UNENROLL, TURN_END y F7: **0
  discrepancias, 0 SQLSTATE**.
- **D1b**: se fuerzan las 5 rutas de rechazo que D1 no alcanzó (E8a NOT_FOUND y NOT_ELIGIBLE, C8 ENROLLMENT_INVALID,
  B7 INVITATION_INVALID, TURN_END NOT_RESERVED), 50 repeticiones cada una. Hay **una discrepancia sistemática (K-1)** y
  0 en las demás.
- La etapa formal de cobertura solo auditaba rutas `OK`. Por eso **no** se dio por buena la auditoría con la batería sola.
- J-expire no pasa por `Op`. Su cobertura está en la regla de la guardia (`reserved → expired` solo si
  `OLD.expires_at <= now()`) y en J-1…J-6.

**Estado: NO APROBADO** por K-1 y K-2.

## 6. Punto 2: validez de C9-7

- **D2a**: E8a_student y C3 ejecutados en modo de medición (`label_steps=False`, guardia off, `lock_timeout` 60 s) y en
  modo funcional. Las sentencias son **idénticas y en el mismo orden**, salvo `set_config('application_name')`. El
  conjunto de bloqueos en `pg_locks` es **idéntico**.
- **D2b**: se reprodujeron los scripts pgbench F1 **realmente usados** en la batería (`advisory_pass1/starvation_scripts`)
  leyendo `pg_locks`. Los bloqueos que faltan y los que sobran son 0.
- **D2c**: pgbench (`-c 8 -t 200`) con la guardia **activa**: 1600 transacciones, 0 fallos. Es decir, la carga no
  esquiva el protocolo.
- **D2d**: coste de la guardia, solo informativo (E8a p50 ≈ 3,5 → 5,2 ms; C3 1,6 → 2,4 ms).
- Las esperas medidas en la batería son `Lock:advisory`: la sesión medida espera en el mecanismo advisory, no en otro.
- La única diferencia es la instrumentación (etiquetas de paso) y la guardia. La guardia no forma parte del protocolo:
  es un detector de omisiones del arnés.

**Estado: APROBADO (local).**

## 7. Punto 3: espacio de claves

Detalle en `docs/CLAVES_ADVISORY.md`.

- **Construcción:** `pg_advisory_xact_lock[_shared](ns int4, key int4)`. `ns` = rango R1…R9, constante por tipo de
  recurso. `key = ('x' || substr(md5(uuid::text), 1, 8))::bit(32)::int`, es decir, los 32 primeros bits del MD5 del UUID
  en texto.
- **Etiqueta del bloqueo:** (base de datos, classid = ns, objid = key, objsubid = 2).
- **Espacio efectivo:** 2³² claves por espacio de nombres. R6 lo comparten dos tablas.
- **n²/2³³ es el número esperado de pares en colisión** dentro de un espacio de nombres con n recursos distintos
  (n(n−1)/2 pares × 2⁻³²).
  - Vale 1 hacia n ≈ 92 682.
  - Con 10⁶ membresías, unos 116 pares.
  - Es inevitable a escala real; por eso importa que la colisión sea **inocua**.
- Lo relevante en ejecución es la probabilidad de que dos transacciones **concurrentes** choquen: ≈ m/2³² por par, con m
  el número de claves retenidas a la vez.
- **Una colisión solo añade serialización:**
  - V-ADV-3 (escenarios con UUIDs deliberadamente en colisión): 0 pérdidas de exclusión, V limpio, 0 interbloqueos en
    1000 repeticiones con orden inverso.
  - D4 lo muestra entre `invitations` y `class_join_codes`, que comparten R6: espera falsa y resultados correctos.
  - Los bloqueos se toman en orden ascendente de clave y sin duplicados, así que una colisión no puede invertir el orden.
- **Riesgo abierto:** con claves de 32 bits la contención falsa crece con la escala. La mitigación propuesta es
  `pg_advisory_xact_lock(bigint)` con 64 bits de hash y el rango codificado en la clave, o un namespace por tabla.
  Está pendiente y sin ejecutar.

## 8. Punto 4: coherencia temporal de P2 / E8a

- E8a toma `now()` = `transaction_timestamp()` **antes** de esperar R3/R4/R6/R7. P2 compara `expires_at > now()` y
  escribe `anonymized_at = now()`.
- V3 usa la **misma regla** (`expires_at > anonymized_at`), así que E8a y V3 son coherentes entre sí. J-expire **no es
  necesario** para P2: J-5 aprobado y D3-a con V limpio. Pero el instante es **obsoleto** respecto de la comprobación
  efectiva (T-1).
  - El error es conservador: puede diferir una anonimización legítima, nunca anonimizar con un turno vigente.
  - Aun así no cumple el requisito de que el instante sea coherente con la comprobación efectiva tras las esperas.
- El mismo patrón en C6 (T-2) va en la dirección insegura.
- **Parche propuesto (no aplicado):** `patches/0001-instante-efectivo-P2-C6-F1.patch`. Toma
  `t_check = clock_timestamp()` **después** de todos los bloqueos y lo usa para P2, `anonymized_at` y `removed_at`; C6
  usa `clock_timestamp()`; F1 usa `clock_timestamp() + 10 min`. V3 sigue siendo coherente porque compara con
  `anonymized_at = t_check`.
  - Verificado solo como variante de herramienta: D3-b `ANONYMIZED` con V3 = 0; D3-c (control con turno vigente)
    `DEFERRED(in_flight_turn)`.

**Estado: RECHAZADO** hasta aplicar el parche y pasar la regresión.

---

## 9. Recomendación

1. **Adoptar `advisory` como mecanismo candidato.** Es el único que cumple C9-7: 12/12 celdas, máximo 0,34 s con
   W = 128. `gate` y `rows` fallan por la misma causa estructural (FOR SHARE no se encola detrás de un escritor en
   espera), y sin justificación no hay una tercera opción que proponer.
2. **No declarar aprobada PoC-G.** Antes hay que hacer, en **commits nuevos** separados de dfd6c3e:
   - P-A1: truncar antes de cada mezcla, comprobar el estado inicial limpio y truncar al final de INT-19 (A-1).
   - P-A2: contar los pendientes con el instante de la pasada de J (A-2), y registrar `expires_at` y el instante de J de
     cualquier pendiente que quede, para que la comprobación sea diagnóstica.
   - P-T: `patches/0001` (T-1, T-2, T-3).
   - P-K: bloquear por **parámetro** en las adquisiciones por id (K-1) y decidir la operación de alta de membresía (K-2).
   - Decidir sobre claves de 64 bits.
3. **Regresión necesaria tras los parches.**
   - Batería `advisory` **completa** en las dos pasadas. P-T cambia el cuerpo de E8a, C6 y F1, que intervienen en todas
     las etapas, incluidas la carrera y la inanición: no se reutiliza nada.
   - Repetir D1/D1b/D2/D3/D5.
   - Nuevos casos deterministas: E8a con turno que vence durante la espera, y C6 con código que caduca durante la espera.
   - Regresión de A-1: `--stages int19 mix` con la carrera reutilizada debe dar V = 0 en el primer tick.
   - La mezcla de `rows` solo si se quiere cerrar su C9-3: no cambia la decisión.
4. **Siguiente fase**, solo después: validación en Supabase con las funciones reales, RLS, Edge Functions y el pooler. Hay
   que comprobar allí que los bloqueos transaccionales de aviso se comportan igual detrás de Supavisor en modo
   transacción y que ninguna función los toma dentro de bloques `EXCEPTION` (V-ADV-2).

## 10. Documentos

`docs/RESOLUCION_v035.md` (O-1, D-1…D-5, reutilización, C9-3), `docs/MECANISMOS.md` (comparativa), `docs/COBERTURA_ADVISORY.md`
(matriz), `docs/CLAVES_ADVISORY.md`, `docs/DEFECTO_TEMPORAL_P2.md`, `docs/DEFECTO_AISLAMIENTO_MEZCLA.md`, `docs/TRAZABILIDAD.md`,
`docs/RIESGOS.md`, `docs/DESVIACIONES.md`, `results/v035/VERDICT.md` (generado), `results/v035/comparison.json`.
