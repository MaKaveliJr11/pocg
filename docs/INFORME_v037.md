# PoC-G v0.3.7: informe final de la corrección de hallazgos (fase E)

- **Código probado:** commit `9f203762ac627d5a40c908a920dceb9567e8b68b`, con el árbol limpio en las cuatro tandas de la batería.
- **Instancia:** PostgreSQL 16.15 **local** (puerto 54329), mecanismo `advisory`, perfil `full`, dos pasadas con semillas distintas.
- **Alcance:** es código de **prueba**. No valida Supabase, RLS, Edge Functions ni las funciones de producción.
- **Detalle técnico:** las decisiones y el diseño están en `docs/DECISIONES_v037.md`, y las desviaciones en `docs/DESVIACIONES.md`.

## Veredicto actualizado y su alcance exacto (punto 11)

**Consolidado de las dos pasadas: APROBADO (local)**, según `tools/v036_report.py results/v037 --expect-commit 9f20376`, que
terminó con salida 0.

Las comprobaciones de coherencia E1–E6 pasaron:

- mismo commit en el veredicto, el entorno y cada etapa;
- árbol limpio y sin etapas ajenas;
- mismo mecanismo y perfil `full` completo;
- semillas distintas (1001 y 2002);
- el mismo conjunto de criterios en las dos pasadas.

Cada pasada está APROBADA globalmente y cada criterio está APROBADO en ambas.

**Qué significa:** con el código de prueba de ese commit, en PostgreSQL 16 local, se cumplen:

- los criterios C.9, que **no se han cambiado**;
- los criterios adicionales V-ADV, V-K, V-T y V-A1;
- los nuevos V-R y V-I.

**Qué no significa:**

- Supabase no está validado (ni conexiones, ni pooler, ni RLS, ni roles, ni Edge Functions).
- No hay funciones SQL de producción.
- **No está listo para producción.**
- Las decisiones pendientes (§7) no están resueltas.

Niveles de corrección de los hallazgos:

| Nivel | Estado |
|---|---|
| Corregido en el modelo local | Sí, H1–H23 (§3) |
| Corregido y verificado con pruebas deterministas | Sí: V-I (54 casos × 200 por pasada), V-R órdenes A/B (200 por celda), integridad e INT-19 |
| Corregido y verificado bajo concurrencia | Sí, en PostgreSQL local: V-R carrera (10.000 por celda), mezcla 4 × 30 min, C9-3 y C9-7 |
| Validado en Supabase | **No.** No se ha empezado, por instrucción expresa |
| Validado para producción | **No** |

## 1. Hallazgos confirmados

Todos los hallazgos de la auditoría se reprodujeron con las operaciones reales sobre `48c328c` (fase A, 19 casos de reproducción).
La tabla completa está en `DECISIONES_v037.md` §0.

- **Reinscripción después de UNENROLL:**
  - **H1–H4:** C6, C7, B3 y B7 trataban cualquier conflicto como «ya inscrito». B3 y B7 devolvían `OK` con la fila en `removed`.
  - **H5:** M1 reactivaba la membresía y dejaba la inscripción en `removed`.
  - **H6:** M1 ignoraba `klass` si la membresía ya estaba activa.
- **Relaciones entre entidades (multi-tenant):**
  - **H7–H10:** C6, C7, B3 y B7 aceptaban códigos, invitaciones, clases o perfiles de otra clase u organización. Por ejemplo, B7
    activaba el perfil del profesor.
  - **H11:** M1 no validaba rol, estado ni perfil.
  - **H15–H16:** C8 y UNENROLL no comprobaban (S, K); solo los frenaba la guardia de prueba.
  - **H17:** UNENROLL devolvía `OK` sobre una inscripción inexistente.
  - **H18:** F1 no relacionaba actividad, clase, inscripción y organización.
- **H12 — TURN_END:** confirmaba un turno vencido.
- **Contador de la mezcla e informe consolidado:**
  - **H13:** el contador de la mezcla mezclaba unidades.
  - **H14:** el consolidado no comprobaba la coherencia de la evidencia.
- **H19 — la batería no podía detectar H1–H6.**
- **Encontrados durante la corrección:**
  - **H20:** a la matriz de escrituras le faltaba una ruta de M1.
  - **H21:** INT-19 contaba las comprobaciones extra con una lista fija.
  - **H22:** una regresión que introduje yo en un control negativo.
  - **H23:** dos pruebas mías desfasadas (J-4 y K2-1).

## 2. Hallazgos que ya no aplicaban, o solo en parte

- **H12:** la falta era de implementación, no de especificación. La regla **ya existía** en el maestro v0.3 (F5: «turno
  `reserved` y vigente; si no, `TURN_EXPIRED`»). `RESOLUCION_v035.md` §1.2 la marcó como pendiente por error. Se implementó la regla
  existente y no se decidió nada nuevo.
- **H14:** solo en parte. `v036_report.py` **sí** emitía un consolidado por mecanismo. Le faltaban las comprobaciones de commit,
  mecanismo, árbol limpio, perfil, semillas y veredicto global de cada pasada.
- **H13, la cifra:** las 4.053.682 «operaciones de aplicación» incluían **131.698 SKIP** (operaciones que no se ejecutaron por
  falta de candidato).
  - Las operaciones ejecutadas fueron **3.921.984**.
  - La suma 3.921.984 + 131.698 + 1.422 ejecuciones de J + 196.020 turnos expirados = 4.251.124 explica la cifra de la auditoría.
  - El consolidado histórico se reemitió en `results/v036/VERDICT_reemitido_v037.{md,json}`, que **sigue siendo APROBADO
    (local)** con las unidades separadas. El `VERDICT.md` original no se modificó: su fecha es anterior a v0.3.7 y las sumas
    SHA-256 de las dos pasadas siguen verificándose.

## 3. Correcciones implementadas

Todas están en el commit `9f20376`.

- **Reinscripción (D1–D4, D7):** tablas de transición explícitas (`T_C6`, `T_C7`, `T_INV`, `T_M1`). `ensure_enrollment` relee el
  estado bajo R7 X.
  - **C6:** `removed` → `pending`, gastando un uso. `active` o `pending` → idempotente, sin gastar uso.
  - **C7:** `removed` → `active`. `pending` → `ALREADY_PENDING`, y la aprobación sigue en C8.
  - **B3 y B7:** la inscripción queda `active`, distinguiendo `OK`, `REACTIVATED`, `PROMOTED` y `ALREADY_ENROLLED`.
  - **M1 con `klass`:** asegura la inscripción también con `ALREADY_MEMBER`, y devuelve `MEMBRESÍA/INSCRIPCIÓN`.
  - **UNENROLL:** inexistente o ajena → `NOT_FOUND`. Ya retirada → `INVALID_STATE_TRANSITION`. Ya no devuelve `OK` sin una
    transición.
- **Relaciones (H7–H11, H15–H18):** las validaciones están **en las operaciones**, no solo en la guardia.
  - C6, C7, B3, B7, C8 y UNENROLL comprueban código o invitación ↔ clase ↔ estudiante ↔ perfil ↔ organización, y (S, K).
  - F1 comprueba actividad ↔ clase ↔ inscripción ↔ organización.
- **M1 (D5):**
  - no cambia el rol (`ROLE_MISMATCH`);
  - `target_status` ∈ {`active`, `suspended`};
  - las reglas de perfil se cumplen (`PROFILE_INVALID`), con la excepción B5 documentada;
  - `klass` solo se acepta con rol `student` y membresía `active`.
- **D6:** al reactivar no se borran `removed_at` ni `removal_reason`. **No se simula** un registro de eventos (limitación, §8).
- **TURN_END (H12):** devuelve `TURN_EXPIRED` si el turno está vencido en el instante efectivo, que se toma después de R9. El turno
  sigue `reserved` hasta que J lo expira.
- **Protocolo de bloqueos:** se mantiene el orden global R1–R9.
  - R7 X por id en las rutas que reactivan.
  - La guardia exige R4 cuando una inscripción sale de `removed`, y R2 en el INSERT de `memberships`.
  - **M1 toma R2 C del perfil.** No tuvo aprobación explícita (§7).
  - Antes de cambiarlo se comprobó la cobertura de todas las rutas y la ausencia de ciclos: comprobación estática del orden global,
    auditoría `pg_locks`, omisiones, D1b y D6.
- **Invariantes nuevas:**
  - **V8:** ninguna inscripción entre organizaciones distintas ni de alguien que no sea estudiante.
  - **V9:** ninguna conversación cruzada entre organizaciones.
- **Arnés:**
  - contadores de la mezcla separados por unidad y conciliados; si no concilian, el arnés se declara inválido;
  - `tools/v036_report.py` endurecido (E1–E6), con el resultado de cada pasada separado del consolidado;
  - INT-19 cuenta todas las comprobaciones extra.

## 4. Pruebas añadidas

| Prueba | Qué cubre | Cómo se demuestra que puede fallar |
|---|---|---|
| **V-R** (`rscen`): 11 escenarios en órdenes A/B × 200 y 13 de carrera × 10.000 por pasada | UNENROLL frente a C6, C7, B3 y B7; dos reinscripciones simultáneas (C7+C7 y C6+B3); dos altas sin fila previa; E8a frente a reactivación (C7, C6, B3, M1); ids de otra organización | MUT-R1 (restaura «conflicto = inscrito») y MUT-R2 (sin R7): **detectadas en las dos pasadas** |
| **V-I** (`integrity`): 54 casos secuenciales × 200 | Reinscripción e idempotencia, relaciones multi-tenant (H7–H11, H15–H18), M1 (D5), UNENROLL (D7), TURN_END (T-TE-*), historial D6 | Controles positivos `P-*`; los 19 casos de reproducción fallaban con `48c328c` |
| **INT-19-V8V9-sanity** | V8 y V9 detectan relaciones cruzadas inyectadas | Es en sí misma el control negativo |
| **Comportamientos J-3b, J-3c y J-4** | TURN_END frente a vencimiento y J-expire | — |
| **Mezcla** | C6, C7 y B3 eligen pares retirados el 30 % de las veces; resultados permitidos actualizados | La mezcla falla ante cualquier resultado no permitido |
| **`tools/test_v036_report.py`** (15 casos) | El consolidado rechaza otro commit, otro mecanismo, una pasada incompleta, un criterio fallido o inconcluso, una pasada no aprobada, un arnés inválido y una semilla repetida | Control positivo P0 |
| **Rutas de reactivación** (`C6_re`, `C7_re`, `B3_re`, `B7_re`, `M1_class_re`) | Auditoría `pg_locks`, omisiones, guardia; D1b (70 rutas, 70 recetas); D6 | Omisiones detectadas: 225/225 |

**Pruebas modificadas.** Se modificaron dos pruebas y ninguna se rebajó:

- **K2-1:** nuevo resultado compuesto de M1. Es un cambio de contrato D4 documentado.
- **J-4:** ahora acepta que TURN_END termine con `TURN_EXPIRED` antes de que J expire el turno, y sigue exigiendo que el turno
  **nunca** pase a `committed`.

No se eliminó ninguna prueba ni se cambió ningún umbral.

## 5. Pruebas ejecutadas y resultados

Batería formal en `9f20376`, en cuatro tandas: A y C sin la mezcla, B y D con la mezcla. Se ejecutaron sin reutilizar resultados
anteriores, con el árbol limpio y con el registro del servidor revisado en cada ventana.

| Etapa | Pasada 1 (semilla 1001) | Pasada 2 (semilla 2002) |
|---|---|---|
| behaviors (C1) | 18/18 PASS | 18/18 PASS |
| coverage (V-ADV-1/2) | auditoría 66/66, omisiones 225/225, guardia 174/174, TX 9/9 | igual |
| deadlock deliberado (validez del arnés) | 20/20 40P01, como se espera | 20/20 |
| deterministic (C9-2/4/5) | 4.400/4.400 | 4.400/4.400 |
| kscen (V-K1/V-K2) | 41.600/41.600, mutaciones detectadas | 41.600/41.600 |
| **rscen (V-R)** | **124.400/124.400**, MUT-R1 y MUT-R2 detectadas | **124.400/124.400** |
| **integrity (V-I)** | **10.800/10.800** | **10.800/10.800** |
| temporal (V-T) | 5 × 200 PASS | 5 × 200 PASS |
| int19 (C9-6) | 5 corrupciones detectadas, 0 hallazgos con datos válidos | igual |
| a1reg (V-A1) | 4/4 | 4/4 |
| race (C9-1) | 110.000/110.000 | 110.000/110.000 |
| starvation (C9-7) | 6 celdas, 100 % < T_max; máximo 0,33 s | 6 celdas, 100 % < T_max; máximo 0,32 s |
| mix (C.10) | 590.302 + 568.990 operaciones de aplicación | 709.289 + 643.920 operaciones de aplicación |
| C9-3 deadlocks | 0 por SQLSTATE y 0 en el registro | 0 y 0 |

**Mezcla, por unidad:**

- 2.512.501 operaciones de aplicación ejecutadas;
- 88.410 SKIP;
- 1.424 ejecuciones de J-expire;
- 139.270 turnos expirados;
- 0 resultados inesperados y 0 errores del arnés;
- V1–V9 = 0 en las cuatro ejecuciones;
- los contadores concilian en las cuatro.

**Qué se ejerció en la mezcla** (suma de las dos pasadas; muestra que V8 = 0 no es trivial):

| Ruta | Veces |
|---|---|
| C6 `REACTIVATED_PENDING` | 24.561 |
| C7 `REACTIVATED` | 24.761 |
| B3 `REACTIVATED` | 20.954 |
| B3 `PROMOTED` | 69 |
| UNENROLL `OK` | 131.211 |
| UNENROLL `INVALID_STATE_TRANSITION` | 34.189 |
| TURN_END `TURN_EXPIRED` | 271 |

**Herramientas posteriores:**

- `tools/test_v036_report.py`: 15/15 PASS.
- `tools/xaudit_dynamic.py` (`results/v037/posterior/20261217-052024`):
  - D1 y D1b: 0 discrepancias, 70 rutas;
  - D2a–d PASS;
  - D5 y D5b PASS;
  - D6 sin hallazgos, con el control negativo detectado.
- `tools/xaudit_static.py`: 0 discrepancias, mismo orden en todas las operaciones.

**Evidencia:**

- La evidencia está en `results/v037/`, que **no está versionado** (`results/` está en `.gitignore`, igual que en v0.3.6).
- `results/v037/SHA256SUMS_v037.txt` tiene 151 ficheros; su propio sha256 es `e6a17f54…c5ca75`.
- Cada pasada tiene su `SHA256SUMS`, y los dos se verifican.

**Reproducción:**

1. `scripts/pg_start.sh`.
2. `scripts/v037.sh A|B|C|D`.
3. `.venv/bin/python tools/v036_report.py results/v037 --expect-commit 9f20376`.

## 6. Pruebas no ejecutadas y por qué

- **Supabase:** no se ha empezado, por instrucción expresa. Nada de este informe vale para Supabase.
- **Funciones SQL de producción, RLS, permisos, orquestador y OpenAI:** están fuera de alcance, por instrucción expresa.
- **Mecanismo `rows`:** no se ejecutó en esta batería. Solo se consolidó `advisory`, que es el protocolo adoptado.
- **Rutas que la mezcla no ejerció:**

  | Ruta | Dónde está cubierta |
  |---|---|
  | Reactivación vía B7 (en la mezcla B7 solo dio `OK`) | Solo V-R (`R-UN-B7`) y V-I |
  | M1 con `klass` sobre una membresía existente (en la mezcla solo `CREATED/CREATED`) | Solo V-R (`R-E8a-M1`) y V-I |
  | M1 por la rama `ROLE_MISMATCH`, `PROFILE_INVALID` o `VALIDATION_FAILED` | Solo V-I |

- **Mutaciones específicas de H7–H11 y H15–H18 bajo concurrencia:** no hay. Su detección se basa en los casos secuenciales de V-I,
  en V8 y V9, y en la reproducción contra `48c328c`, que no forma parte del repositorio.
- **La alternativa a R2 C en M1** (leer el perfil sin bloquear): no se implementó ni se probó.

## 7. Decisiones pendientes

1. **R2 C en M1:** se añadió sin aprobación explícita. Hay que confirmarlo o elegir la alternativa (`DECISIONES_v037.md` §3.1.3).
2. **F1 ante relaciones que no corresponden:** devuelve `NOT_FOUND`, igual que para una entidad inexistente, para no revelar
   entidades de otra organización. La especificación de F1 no lo detalla.
3. **Resultados nuevos fuera del catálogo del maestro (§9; decía §10 por error, corregido en el cierre, ver `CIERRE_v037.md`):** `REACTIVATED_PENDING`, `ALREADY_PENDING`, `PROMOTED`,
   `PROFILE_INVALID`, `ROLE_MISMATCH`, y `TURN_EXPIRED` y `NOT_FOUND` en TURN_END. Hay que incorporarlos al catálogo o mapearlos.
4. **Historial de retiradas (D6):** depende de los `audit_events` de producción.
5. **Heredadas sin modelar:** en B3 y B7, `max_students`, los modos de ingreso, `max_uses` del código y que la clase esté activa.

## 8. Limitaciones que permanecen

- Es una prueba local en PostgreSQL 16.15 con un arnés Python, no en Supabase. La latencia, el pooler, los roles y RLS no están
  representados.
- Las operaciones son modelos de prueba de las funciones de producción, no las funciones.
- **D6:** en una secuencia de retirada, reactivación y nueva retirada, se pierde la retirada anterior. No hay registro de eventos en
  la PoC. Ya ocurría en v0.3.6 y la reactivación no lo empeora.
- La PoC no modela la extensión de `expires_at` por `start_provider_attempt`.
- La evidencia de `results/` no está versionada en git. Su integridad depende de los manifiestos SHA-256 y de que el contenedor la
  conserve.
- La etapa `cost` solo registra datos y no tiene umbral (`[PENDIENTE]`, sin cambios).

## 9. Ficheros modificados

**Commit `9f20376` (correcciones):**

- `pocg/ops.py`, `pocg/scenarios.py`, `pocg/integrity.py` (nuevo), `pocg/stages.py`, `pocg/mix.py`, `pocg/verdict.py`
- `pocg/verify.py`, `pocg/coverage.py`, `pocg/behaviors.py`, `pocg/int19.py`
- `sql/guard_advisory.sql`
- `scripts/v037.sh` (nuevo)
- `tools/v036_report.py`, `tools/test_v036_report.py` (nuevo), `tools/xaudit_dynamic.py`, `tools/xaudit_static.py`,
  `tools/out/xaudit_static.json`
- `docs/DECISIONES_v037.md` (nuevo), `docs/DESVIACIONES.md`, `README.md`

**Commit de cierre (este):**

- `docs/INFORME_v037.md`, nuevo.
- `tools/out/xaudit_static.json`, regenerado sobre `9f20376`. Solo cambian 4 números de línea de las referencias, porque el
  fichero que se versionó en `9f20376` se generó antes de los últimos ajustes de ese commit. Los hallazgos no cambian.

**Fuera de git:**

- `results/v037/` (evidencia nueva);
- `results/v036/VERDICT_reemitido_v037.{md,json}` (fichero nuevo; el original no se tocó).

No hubo cambios destructivos: no se eliminaron pruebas, evidencia ni historial.

## 10. Commit final y estado del repositorio

- Código probado: `9f20376`. Commit del informe: `1bced01`; este apartado se completa en el commit siguiente, que solo toca este
  fichero.
- El código no cambia después de `9f20376`. Comprobación: `git diff 9f20376 HEAD -- pocg sql scripts tools/*.py` no muestra nada.
- El árbol queda limpio.
