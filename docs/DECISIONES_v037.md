# PoC-G v0.3.7: corrección de los hallazgos de la auditoría independiente

Base: commit `48c328c` (código probado en v0.3.6: `a7daefa`). Todo es código de **prueba** en PostgreSQL 16 **local**: no son las
funciones de producción y nada de esto valida Supabase.

La evidencia de v0.3.6 (`results/v036/`) es **histórica** y no se reutiliza. La única escritura nueva en ese directorio es el
consolidado reemitido `results/v036/VERDICT_reemitido_v037.{md,json}`; el `VERDICT.md` original no cambia y su sha256 se comprueba.

## 0. Diagnóstico (fase A)

Cada hallazgo se reprodujo ejecutando las operaciones reales del repositorio, con la guardia activa, en un esquema desechable. El
script de reproducción no forma parte del repositorio. Los 19 casos se reprodujeron con el código de `48c328c` y dejaron de
reproducirse con el de v0.3.7.

| # | Hallazgo | Estado en `48c328c` |
|---|---|---|
| H1–H4 | C6, C7, B3 y B7 tratan cualquier conflicto de `ON CONFLICT DO NOTHING` como «ya inscrito» | Confirmado. C6 y C7 devolvían `ALREADY_ENROLLED` y B3 y B7 **`OK`**, con la fila en `removed` |
| H5 | M1 reactiva la membresía y deja la inscripción en `removed` | Confirmado |
| H6 | M1 con membresía activa ignora `klass` | Confirmado: `ALREADY_MEMBER` sin inscripción |
| H7–H10 | C6, C7, B3 y B7 no relacionan código, invitación, clase, estudiante, perfil y organización | Confirmado. Ejemplos: inscripción con el código de una clase de otra organización; B7 activaba el perfil del profesor |
| H11 | M1 no valida rol, estado ni perfil | Confirmado: `active` con perfil `pending`, `target_status='removed'`, reactivación de un profesor pedido como estudiante |
| H12 | TURN_END confirma un turno vencido | Confirmado. **La regla ya existía** (maestro v0.3, F5: «turno `reserved` y vigente; si no, `TURN_EXPIRED`»). `RESOLUCION_v035.md` §1.2 la marcó como pendiente por error |
| H13 | El contador de la mezcla mezcla unidades | Confirmado. Además, las 4.053.682 «operaciones de aplicación» de la auditoría incluyen **131.698 SKIP** (operaciones no ejecutadas por falta de candidato). Las ejecutadas son **3.921.984**, y 3.921.984 + 131.698 + 1.422 + 196.020 = 4.251.124 |
| H14 | `v036_report.py` sin comprobaciones de coherencia | Confirmado en parte. **Corrección a mi diagnóstico de la fase A:** la herramienta sí emitía una línea de consolidado por mecanismo. Lo que faltaba: comprobar commit, mecanismo, árbol limpio, perfil, semillas distintas y el veredicto global de cada pasada, y separar las unidades de la mezcla |
| H15 | C8 no comprueba que la inscripción sea de (S, K) | Confirmado. Solo la guardia de prueba lo frenaba (`PX001`) |
| H16 | UNENROLL tampoco | Igual que H15 |
| H17 | UNENROLL devuelve `OK` sobre una inscripción inexistente | Confirmado |
| H18 | F1 no relaciona actividad, clase, inscripción y organización | Confirmado: creaba el turno |
| H19 | La batería no podía detectar H1–H6 | Confirmado: la mezcla aceptaba esos resultados y C.6 no tiene escenarios de reinscripción |

Durante la implementación aparecieron cuatro problemas más:

- **H20 — guardia (D6):** a la matriz `WRITES` le faltaba el UPDATE de `memberships` en la ruta `M1_class_re`. Lo detectó la
  auditoría independiente D6 en la primera ejecución de desarrollo. Corregido.
- **H21 — INT-19:** las comprobaciones extra se contaban con una lista fija, así que una comprobación nueva que fallara habría
  quedado fuera del veredicto sin aviso. Ahora cuenta todo registro que no sea un conjunto válido ni una corrupción.
- **H22 — regresión que introduje yo:** mi primer control negativo de V8 y V9 truncaba el esquema de la etapa y borraba las
  corrupciones que A1-R2 necesita. A1-R2 lo detectó (FAIL en la ejecución de desarrollo). El control se movió a un esquema auxiliar.
- **H23 — pruebas mías demasiado estrictas o desfasadas:**
  - J-4: no contemplaba que TURN_END puede terminar (`TURN_EXPIRED`, sin escribir) antes de que J expire el turno.
  - K2-1: esperaba el resultado de M1 de v0.3.6.

  Ambas se corrigieron. El cambio de K2-1 es un cambio de contrato documentado (D4), no una prueba rebajada.

## 1. Decisiones aprobadas (fase B, 2026-12-17)

| # | Decisión | Implementación |
|---|---|---|
| D1 | C6: `removed` → `pending` gastando un uso; `active` o `pending` → éxito idempotente sin gastar uso | `T_C6`. Resultados `REACTIVATED_PENDING`, `ALREADY_ENROLLED`, `ALREADY_PENDING`; `OK` = creación |
| D2 | C7: `removed` → `active`; `pending` → `ALREADY_PENDING`, sin tocarla (la aprobación sigue en C8) | `T_C7`. `REACTIVATED`, `ALREADY_PENDING`, `ALREADY_ENROLLED`; `OK` = creación |
| D3 | B3 y B7: la inscripción queda `active`, distinguiendo creación (`OK`), reactivación (`REACTIVATED`), promoción desde `pending` (`PROMOTED`) y ya activa (`ALREADY_ENROLLED`) | `T_INV`; la invitación pasa a `accepted` en los cuatro casos |
| D4 | M1 asegura la inscripción pedida con `klass` también con `ALREADY_MEMBER`, y devuelve `MEMBRESÍA/INSCRIPCIÓN` | `T_M1[enroll_status]`; `enrollment_result` también en el resultado de la operación |
| D5 | M1: no se cambia el rol al reactivar (`ROLE_MISMATCH`); `target_status` ∈ {`active`, `suspended`}; `active` exige perfil `active`; `suspended` solo con perfil `pending`; `klass` solo con rol `student` (y membresía `active`) | `VALIDATION_FAILED`, `PROFILE_INVALID`, `ROLE_MISMATCH` |
| D6 (modificada) | No perder el historial de retiradas | Ver §1.1 |
| D7 (modificada) | UNENROLL según la especificación: inexistente o ajena → `NOT_FOUND`; ya retirada → `INVALID_STATE_TRANSITION` | Sin resultado `ALREADY_REMOVED`. Como en v0.3.6, `active` y `pending` pasan a `removed` |

**Excepción B5 (D5).** Una cuenta aprovisionada sin activar se modela como membresía `suspended` con perfil `pending` (desviación
D-4 de `DESVIACIONES.md`). Es el único caso en que M1 crea o deja una membresía que no está `active`. Así se representa B5 (alta
pendiente de activación), y B7 la activa después. Con `klass`, M1 exige `active`, porque la inscripción de B5 se crea en B7.

**Otras reglas de M1:** una membresía viva ya `active`, o ya en el estado pedido, devuelve `ALREADY_MEMBER`. Nunca se degrada una
membresía `active` a `suspended`.

### 1.1 D6: el historial de retiradas

- El esquema **no exige** que `removed_at` y `removal_reason` solo existan cuando el estado es `removed`: no hay ningún CHECK.
- Por eso, al reactivar una inscripción **no se borran**. La fila conserva la **última** retirada. La prueba I-D6-history lo comprueba.
- **La PoC no tiene registro de eventos de auditoría y no se simula.** El maestro v0.3 define `audit_events` (`enrollment.removed`,
  `enrollment.created`…) para producción.
- **Limitación:** si una inscripción se retira, se reactiva y se vuelve a retirar, UNENROLL sobrescribe `removed_at` y
  `removal_reason` y la retirada anterior se pierde en la PoC. Esto ya pasaba en v0.3.6; la reactivación no lo empeora.
- Lo que conserva la evidencia: los JSONL de las pruebas registran el resultado de cada operación.

## 2. Cambios de contrato (documentados, no silenciosos)

| Operación | Antes (v0.3.6) | Ahora (v0.3.7) |
|---|---|---|
| C6 | `OK`, `CODE_INVALID`, `ALREADY_ENROLLED` (también sobre `removed` y `pending`) | + `ALREADY_PENDING`, `REACTIVATED_PENDING`; `CODE_INVALID` también por relaciones |
| C7 | `OK`, `NOT_FOUND`, `CLASS_INVALID`, `ALREADY_ENROLLED` | + `ALREADY_PENDING`, `REACTIVATED`; `NOT_FOUND` también si la organización no coincide |
| B3, B7 | `OK` o `INVITATION_INVALID` | + `ALREADY_ENROLLED`, `PROMOTED`, `REACTIVATED`; `INVITATION_INVALID` también por relaciones |
| C8 | `NOT_FOUND` solo por la membresía | `NOT_FOUND` también si la inscripción no es de (S, K) |
| UNENROLL | Siempre `OK` | `OK`, `NOT_FOUND`, `INVALID_STATE_TRANSITION` |
| F1 | `NOT_FOUND` por estados | También por relaciones (actividad, clase, inscripción, organización) |
| TURN_END | `OK`, `NOT_RESERVED` | + `TURN_EXPIRED` (turno vencido: no se confirma) y `NOT_FOUND` (el turno no es de la conversación) |
| M1 | `CREATED`, `REACTIVATED`, `ALREADY_MEMBER`, `ORG_UNAVAILABLE`, `CLASS_INVALID` | + `VALIDATION_FAILED`, `PROFILE_INVALID`, `ROLE_MISMATCH`; con `klass`, `MEMBRESÍA/INSCRIPCIÓN` |

Los resultados de la tabla C.6 (CON-36 a CON-40) **no cambian**, y C9-5 sigue comparándolos con la misma tabla.

## 3. Protocolo de bloqueos

### 3.1 Qué cambia y por qué

1. **R7 X en las rutas que reactivan o leen el estado de una inscripción existente** (C6, C7, B3, B7 y M1 con `klass`). Aprobado.
   - `L_enr` descubre sin bloquear la inscripción (K, S) y toma R7 X por id antes de HOLD. `ensure_enrollment` relee el estado
     bajo ese bloqueo.
   - Es seguro porque el id de (clase, estudiante) es único (UNIQUE), inmutable (la guardia rechaza cambios de identidad) y
     nunca se borra (DELETE denegado).
   - Si la fila no existía al descubrirla y aparece después, solo puede haberla creado otra operación que comparte R3, es decir,
     C7 frente a C7. En ese caso se bloquea con R7 X después de HOLD; R7 sigue siendo el último rango de la operación.
2. **La guardia exige R4 cuando una inscripción pasa de `removed` a otro estado.** Aprobado. Es una relación P1 nueva, igual que
   el INSERT. Todas las operaciones que lo hacen ya tenían R4.
3. **M1 toma R2 C del perfil.**
   - **No estaba en la aprobación explícita**, que hablaba de R7 y R4. Lo añado porque D5 hace que el estado del perfil decida
     el resultado (`active` o `suspended`), y sin el bloqueo B7 (que toma R2 X) podría activar el perfil entre la lectura y la
     escritura de M1.
   - Respeta el orden global: R1 → R2 → R3 sub 0 (ranura) → R3 sub 1.
   - La guardia exige R2 en todo INSERT de `memberships` con `user_id`.
   - Lo cubren la auditoría `pg_locks` y la omisión «M1 sin R2», que la auditoría y la guardia detectan (V-ADV-1).
   - **Queda a tu revisión:** si prefieres no tomarlo, la alternativa es leer el perfil sin bloquear y aceptar un rechazo
     espurio en esa carrera.

### 3.2 Cobertura de rutas y ausencia de ciclos de espera

- **Matriz:** `coverage.SPEC` tiene rutas de reactivación nuevas (`C6_re`, `C7_re`, `B3_re`, `B7_re`, `M1_class_re`) con R7 X
  del par, y R2 C en M1. Las cinco tienen auditoría `pg_locks`, omisión de cada rango y una regla de guardia para cada escritura.
- **Orden global:** `coverage.static_checks` comprueba que cada ruta adquiere los rangos en orden no decreciente (R3S antes de R3).
  Dentro de cada llamada, `pocg_alock` ordena las claves. Por eso dos transacciones no pueden esperarse en ciclo por bloqueos de
  aviso.
- **Esperas que no son de aviso:**
  - Fila FOR NO KEY UPDATE: misma tabla y mismo id, después del bloqueo de aviso correspondiente.
  - Espera del índice único en el INSERT concurrente (C7 frente a C7): el perdedor espera la confirmación del ganador, y el
    ganador no necesita después ningún bloqueo exclusivo que tenga el perdedor.
- **Comprobación empírica:**
  - C9-3: 0 interbloqueos en deterministas, carreras, mezcla e inanición.
  - V-R: incluye las carreras nuevas.
  - El registro del servidor se revisa en las ventanas de cada etapa.
- **Auditoría independiente:**
  - D1b enumera desde el AST 70 rutas, incluido el producto de resultados de M1. Las 4 combinaciones imposibles (`CREATED/` con
    una inscripción previa) se declaran en `INFEASIBLE` con su justificación.
  - D6 contrasta las escrituras observadas por un disparador de catálogo con las declaradas.

## 4. TURN_END frente a turnos vencidos (H12)

- **La regla existe** en el maestro v0.3, F5 `complete_turn`: «turno `reserved` y vigente (si no, `TURN_EXPIRED` y el texto se
  descarta)». TURN_END modela la confirmación de F5, así que se implementa la regla.
- El instante efectivo se toma después del último bloqueo (R9), como en T-1..T-3.
- Un turno vencido queda `reserved` hasta que J-expire lo marca `expired`.
- **P2 no cambia:** P2 y V3 ya ignoraban los turnos vencidos. Lo que cambia es la **política de negocio**: un turno vencido ya no
  puede pasar a `committed`.
- **Pruebas que cambian:**
  - J-3b ahora espera `TURN_EXPIRED`, `reserved` y después `expired`.
  - J-3c es nueva: turno vigente → `committed`.
  - J-4 ahora exige que el turno nunca pase a `committed`.
  - Integridad: T-TE-*.
- **Límite del modelo:** en producción, `start_provider_attempt` extiende `expires_at`. La guardia de prueba prohíbe cambiar
  `expires_at`, y la PoC no modela esa extensión.

## 5. Pruebas nuevas y qué detectan

| Prueba | Detecta | Mutación que demuestra que la prueba puede fallar |
|---|---|---|
| V-R `R-UN-C7`, `R-UN-C6`, `R-UN-B3`, `R-UN-B7` (UNENROLL frente a reinscripción, órdenes A y B y carrera) | H1–H4 bajo concurrencia; relectura bajo R7 | MUT-R1 (restaura «conflicto = inscrito») y MUT-R2 (sin R7) |
| V-R `R-RE-C7C7`, `R-RE-C6B3` (dos reinscripciones) | Doble reactivación o promoción; uso del código gastado una sola vez | MUT-R1, MUT-R2 |
| V-R `R-CR-C7C7` (dos altas sin fila previa, solo carrera) | Una sola fila; el perdedor devuelve `ALREADY_ENROLLED` | — (sin bloqueo observable en orden forzado) |
| V-R `R-E8a-C7`, `R-E8a-C6`, `R-E8a-B3`, `R-E8a-M1` (E8a frente a reactivación) | P1 frente a reinscripción; V1 | MUT-R1 (`R-E8a-C7`) |
| V-R `R-X-ORG` | Relación cruzada entre organizaciones bajo concurrencia | — |
| V-I: 54 casos secuenciales × 200 | Reinscripción e idempotencia (H1–H6, D1–D4, D6), relaciones y aislamiento multi-tenant (H7–H11, H15–H18), M1 (D5), UNENROLL (D7), TURN_END (H12) | Controles positivos `P-*` y la reproducción contra `48c328c` (los 19 casos fallaban) |
| INT-19-V8V9-sanity | V8 (inscripción de otra organización o de un no estudiante) y V9 (conversación cruzada) detectan relaciones inyectadas | Es en sí misma el control negativo |
| `tools/test_v036_report.py` (15 casos) | El consolidado rechaza otro commit, otro mecanismo, pasada incompleta, criterio fallido o inconcluso, pasada no aprobada, arnés inválido y semilla repetida | Control positivo P0 con la evidencia real de v0.3.6 |

**Invariantes nuevas:**

- **V8:** ninguna inscripción cuyas membresía y clase sean de organizaciones distintas, ni de una membresía que no sea de estudiante.
- **V9:** ninguna conversación cuya actividad sea de una clase de otra organización que la del estudiante.

Se comprueban en todas las etapas que ya comprobaban V1–V7.

## 6. Decisiones pendientes

1. **R2 C en M1** (§3.1.3): añadido sin aprobación explícita.
2. **Qué devuelve F1 cuando alguna entidad no corresponde.** He usado `NOT_FOUND`, la misma respuesta que para una entidad
   inexistente, para no revelar la existencia de entidades de otra organización. La especificación de F1 no lo detalla.
3. **Resultados nuevos** (`REACTIVATED_PENDING`, `ALREADY_PENDING`, `PROMOTED`, `PROFILE_INVALID`, `ROLE_MISMATCH`): son de
   la PoC y no figuran en el catálogo de errores del maestro (§9; decía §10 por error, corregido en el cierre, ver `CIERRE_v037.md`).
4. **Historial de retiradas** (D6): queda pendiente de los eventos de auditoría de producción.
5. **Heredadas:** `max_students`, modos de ingreso (`invite_only`, `code_auto`, `code_with_approval`), `max_uses` del código y
   comprobación de la clase activa en B3 y B7. Siguen sin modelar.
