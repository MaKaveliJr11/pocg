# PoC-G v0.3.8: diseño previo a la implementación (revisión 2)

- **Base:** commit `e38d195` (revisión 1 de este diseño).
- **Estado:** **no hay código modificado.** La implementación queda pendiente de tu revisión de este documento.
- **Alcance:** PostgreSQL local. No incluye Supabase ni producción.
- **Fuentes:** maestro v0.3 (revisión 12), v0.2 y parches v0.3.1–v0.3.4, en su versión vigente.
- **Esta revisión incorpora:** tus decisiones X1–X5, las aclaraciones A–F y una contradicción nueva (**X6**, §E.2) que aparece al
  aplicar X4.

## Índice

- §0. Decisiones incorporadas (y X6, pendiente)
- §1. Categorías de resultado (aclaración D, H26)
- §2. Modelo de estados: perfil ≠ membresía ≠ inscripción
- §3. Membresías por rol (R-1)
- §A. Tabla exhaustiva de C6
- §B. Capacidad: rutas, bloqueos, guardia y pruebas
- §C. `max_uses`
- §D. H26: verificación genérica por categoría
- §E. F1 y CON-38
- §F. Compatibilidad (X1 y X4)
- §4. Protocolo de bloqueos v0.3.8 (todas las operaciones)
- §5. Traducción de códigos internos (R-3)
- §6. Decisiones cerradas
- §7. Limitaciones explícitas de la PoC
- §8. Desviaciones respecto al maestro que permanecen
- §9. Ficheros y contratos que cambian
- §10. Riesgos de concurrencia pendientes
- §11. Matriz de pruebas y mutaciones

## 0. Decisiones incorporadas

| Id | Decisión | Fuente |
|---|---|---|
| D5-a | Recuento = membresías de **estudiante** `active` o `pending`, sin anonimizar. Solo lo aumenta la **entrada** de una membresía en ese conjunto. Un resultado idempotente nunca falla por capacidad | Tu autorización v0.3.8 |
| D5-b | Límite no definido al aumentar el recuento → `INTERNAL` (`details.reason = entitlement_not_configured`) más una alerta. Nunca `ENTITLEMENT_LIMIT` | Ídem |
| D5-c | Con el código agotado, un estudiante ya inscrito → `ALREADY_ENROLLED`, sin gastar uso, **solo después** de validar autenticidad, vigencia, revocación, pertenencia y autorización (§A) | Ídem |
| D5-d | B3 con la clase archivada → `INVITATION_INVALID`, sin consumir la invitación. B7 activa e inscribe aunque la clase esté archivada. **Esa inscripción no da acceso a actividades ni al chat** (F1 lo rechaza, §E) | Ídem |
| R-1 (a) | Unicidad `(organization_id, user_id, role)` entre las membresías vivas; desaparece `ROLE_MISMATCH` | Ídem |
| R-2 | C8 devuelve `INVALID_STATE_TRANSITION` cuando la inscripción no está `pending`. Al aprobar, activa también la membresía `pending` | Ídem + maestro C8 |
| R-3 | M1 es interno. Las operaciones públicas traducen sus códigos (§5). No se publican códigos internos | Ídem |
| H24 / H25 / H26 | §4, §D | Ídem |
| **X1 (a)** | Perfil `provisioned` / `active`. Membresía `pending` / `active` / `suspended` (**solo** suspensión administrativa) / `removed`. B5: perfil `provisioned` + membresía `pending`. B7: membresía `pending` → `active` y perfil `provisioned` → `active` | Tu decisión X1 |
| **X2 (a)** | B3 sigue exigiendo una membresía de estudiante `active` y **no** crea ni reactiva membresías. **Limitación declarada:** la parte de B3 que exige el maestro (crear o reactivar la membresía, capacidad) **no se implementa ni se valida** en v0.3.8 | Tu decisión X2 |
| **X3 (a)** | Reingreso con `code_auto` y membresía retirada → membresía `pending` + inscripción `pending`; gasta un uso (§C) y aumenta el recuento | Tu decisión X3 |
| **X4 (b)** | F1 rechaza las clases archivadas (`ASSIGNMENT_UNAVAILABLE`, maestro §9). Se elimina la excepción D-3. CON-38 se reconstruye (§E) | Tu decisión X4 |
| **X5** | Códigos: `ALREADY_ASSIGNED`, `ALREADY_COMMITTED` (idempotentes, §1), `INVALID_STATE_TRANSITION`, `FORBIDDEN`, `NOT_FOUND`, `CLASS_ARCHIVED`, `TURN_EXPIRED` | Tu decisión X5 |
| **X6** | **Pendiente: necesito tu decisión** (§E.2) | Nueva |

## 1. Categorías de resultado (aclaración D, H26)

Cada resultado de cada operación pertenece a **una sola** categoría. La categoría determina qué comprueba la verificación
genérica (§D).

| Categoría | Significado | Escrituras permitidas | Postcondición |
|---|---|---|---|
| **T: éxito con transición** | La operación realizó la transición que promete | Exactamente las del contrato | El estado final es el prometido **y** al menos una fila prometida cambió |
| **I: éxito idempotente** | El estado ya era el prometido; **no hay transición nueva** | Ninguna, salvo efectos secundarios declarados (B3/B7 consumen la invitación aunque la inscripción ya estuviera activa) | El estado prometido se cumple. **No se exige** ningún cambio |
| **E: error** | Rechazo | **Ninguna** (la transacción no escribe nada) | Las entidades afectadas no cambian |

`ALREADY_ASSIGNED` y `ALREADY_COMMITTED` son de categoría **I**. **No son transiciones**, y la verificación rechaza que cualquier
`OK` (categoría **T**) se produzca sin cambios.

**Catálogo de categorías.** No hay ningún otro resultado.

| Operación | T | I | E |
|---|---|---|---|
| B5 | `OK` (con `membership_status`) | `ALREADY_MEMBER` | `VALIDATION_FAILED`, `ORG_UNAVAILABLE`, `ENTITLEMENT_LIMIT`, `INTERNAL` |
| C6 | `OK`, `REACTIVATED_PENDING` (con `membership_status` y `enrollment_status`) | `ALREADY_ENROLLED`, `ALREADY_PENDING` | `CODE_INVALID`, `ENTITLEMENT_LIMIT`, `INTERNAL` |
| C7 | `OK`, `REACTIVATED` | `ALREADY_ENROLLED`, `ALREADY_PENDING` | `NOT_FOUND`, `CLASS_ARCHIVED` |
| C8 | `OK` | — | `NOT_FOUND`, `INVALID_STATE_TRANSITION` |
| B3 | `OK`, `REACTIVATED`, `PROMOTED` | `ALREADY_ENROLLED` (consume la invitación) | `INVITATION_INVALID`, `ORG_UNAVAILABLE` |
| B7 | `OK`, `REACTIVATED`, `PROMOTED`, `ALREADY_ENROLLED`. Las cuatro activan el perfil y la membresía, así que **siempre hay transición** | — | `INVITATION_INVALID` |
| UNENROLL | `OK` | — | `NOT_FOUND`, `INVALID_STATE_TRANSITION` |
| F1 | `OK` | — | `NOT_FOUND`, `ACCOUNT_SUSPENDED`, `ORG_UNAVAILABLE`, `ASSIGNMENT_UNAVAILABLE` |
| TURN_END | `OK` | `ALREADY_COMMITTED` | `TURN_EXPIRED`, `NOT_FOUND` |
| C1 | `OK` | — | `TEACHER_INVALID` |
| C3 (desarchivar), ARCHIVE | `OK` | — | `NOT_FOUND`, `FORBIDDEN`, `TEACHER_INVALID`, `INVALID_STATE_TRANSITION` |
| C4 | `OK` | `ALREADY_ASSIGNED` | `NOT_FOUND`, `TEACHER_INVALID` |
| E8a | `ANONYMIZED` | `ALREADY_ANONYMIZED` | `DEFERRED(motivo)` y `NOT_ELIGIBLE`: sin escrituras, categoría E para esta comprobación |
| ORG_UPDATE (auxiliar) | `OK` | — | `NOT_FOUND`, `INVALID_STATE_TRANSITION` (sin cambios) |
| M1 (interna) | `CREATED`, `REACTIVATED` (y `…/inscripción`) | `ALREADY_MEMBER` | `VALIDATION_FAILED`, `PROFILE_INVALID`, `ORG_UNAVAILABLE`, `CLASS_INVALID`, capacidad |

## 2. Modelo de estados: perfil ≠ membresía ≠ inscripción (X1)

| Entidad | Estados v0.3.8 | Cambios |
|---|---|---|
| Perfil (`profiles.account_status`) | `provisioned` (aprovisionado por B5, sin activar), `active` | Antes: `pending`. Se renombra a `provisioned` (maestro) |
| Membresía (`memberships.status`) | `pending` (B5, o `code_with_approval`; **cuenta** para la capacidad), `active` (cuenta), `suspended` (**solo** suspensión administrativa, A4; no cuenta), `removed` (no cuenta; con `anonymized_at` es terminal) | Se añade `pending`. `suspended` deja de significar «activación pendiente» (D-4 desaparece) |
| Inscripción (`class_enrollments.status`) | `pending`, `active`, `removed` | Sin cambios |

**Reglas de M1 (núcleo) sobre el perfil:**

- `target = active` exige el perfil `active`.
- `target = pending` admite el perfil `provisioned` (B5) **o** `active` (C6 `code_with_approval`).
- Un perfil `provisioned` solo admite `target = pending`.

**M1 nunca degrada ni activa** una membresía `pending`:

- La activación es de B7 (activación de la cuenta) o de C8 (aprobación).
- Si la membresía viva ya está `pending` o `active` → `ALREADY_MEMBER`, con `membership_status` igual al estado real.

## 3. Membresías por rol (R-1)

| Elemento | v0.3.8 |
|---|---|
| Índice único parcial | `(organization_id, user_id, role) WHERE anonymized_at IS NULL AND user_id IS NOT NULL` |
| Ranura R3 sub 0 | `pocg_akey_slot(org, usuario, rol)`: el hash incluye el rol |
| V7 | Como mucho una membresía viva por (org, usuario, rol) |
| M1 | Descubre la viva de (org, usuario, **rol**); `ROLE_MISMATCH` desaparece |
| Guardia | El INSERT en `memberships` exige la ranura (org, usuario, rol) |
| E8a | Ya trabaja por id de membresía: no toca otras membresías del usuario (T-ROLE-2) |
| B7 | Activa el perfil y **solo** la membresía S. Otras membresías del usuario quedan como estén (V-I `I-ROLE-B7`) |
| Consultas revisadas | Descubrimiento y ranura de M1, V7, recetas de D1b, guiones de pgbench (no usan la ranura), análisis estático. El resto ya trabaja por id de membresía |

## A. Tabla exhaustiva de C6

### A.1 Contrato y orden de evaluación

- **Entrada (maestro C6):** el usuario actor (perfil) y el código. La clase se deriva del código y la organización, de la clase.
  - La PoC deja de recibir `student` y `klass`.
  - `new_id` es un parámetro del arnés para una membresía nueva.
- **Orden de evaluación después de HOLD.** Cada paso solo se alcanza si el anterior pasa:
  1. **Autenticidad y vigencia.** El código existe, `status = active` (no revocado), `expires_at > t` (instante efectivo después
     del último bloqueo), su clase existe, la clase está `active` y la organización está `active`. Si falla → `CODE_INVALID`.
  2. **Actor.** El perfil está `active` (un perfil `provisioned` no canjea). Si no → `CODE_INVALID`.
  3. **Autorización por modo.**
     - `invite_only`: exige una membresía de estudiante **`active`** en la organización.
     - `code_with_approval` y `code_auto`: rechazan la membresía **`suspended`**; el código no salta una suspensión
       administrativa.
     - Si falla → `CODE_INVALID`.
  4. **Idempotencia.** Con la membresía `active` o `pending` y la inscripción `active` → `ALREADY_ENROLLED`; con la inscripción
     `pending` → `ALREADY_PENDING`.
     - **Ningún uso** ni cambio de recuento, aunque el código esté agotado (D5-c).
     - Nunca se llega aquí con un código revocado, vencido, inexistente, ajeno o sin autorización: lo cortan los pasos 1–3.
  5. **`max_uses`.** Si `max_uses` no es nulo y `use_count ≥ max_uses` → `CODE_INVALID`.
  6. **Capacidad**, solo si la membresía **entra** en el conjunto contado. Si se alcanza el límite → `ENTITLEMENT_LIMIT`; si el
     límite es nulo → `INTERNAL`.
  7. **Escritura** (§A.2). `use_count + 1` si y solo si se crea o reactiva la **inscripción** (§C).
- **«Código ajeno».** La clase sale del propio código, así que en C6 no se puede pedir otra clase. «Ajeno» significa un código de
  una organización en la que el actor **no está autorizado** (`invite_only` sin membresía activa) → `CODE_INVALID`.
  - En `code_with_approval` y `code_auto`, el código es precisamente la vía de entrada de un usuario sin membresía (maestro). La
    autorización viene del código válido.

### A.2 Combinaciones

En todos los casos, el código es auténtico, no está revocado, está vigente, su clase está activa, su organización está activa y
el perfil del actor está `active`, salvo que la fila diga lo contrario.

- **Δuso** = cambio de `use_count`.
- **Δcap** = cambio del recuento de capacidad.

| # | Modo | Membresía de estudiante del actor | Inscripción (clase, membresía) | Código | Resultado público (categoría) | Perfil final | Membresía final | Inscripción final | Δuso | Δcap |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | cualquiera | `active` | `active` | Válido, con usos | `ALREADY_ENROLLED` (I) | active | active | active | 0 | 0 |
| 2 | cualquiera | `active` | `active` | Válido, **agotado** | `ALREADY_ENROLLED` (I), D5-c | active | active | active | 0 | 0 |
| 3 | cualquiera | `active` | `active` | **Revocado** | `CODE_INVALID` (E) | active | active | active | 0 | 0 |
| 4 | cualquiera | `active` | `active` | **Vencido** | `CODE_INVALID` (E) | active | active | active | 0 | 0 |
| 5 | cualquiera | cualquiera | cualquiera | **Inexistente** | `CODE_INVALID` (E) | sin cambios | sin cambios | sin cambios | 0 | 0 |
| 6 | `invite_only` | **ninguna** (código de otra organización) | — | Válido | `CODE_INVALID` (E) | active | — | — | 0 | 0 |
| 7 | cualquiera | cualquiera | cualquiera | Válido; **clase archivada** u **organización suspendida** | `CODE_INVALID` (E) | sin cambios | sin cambios | sin cambios | 0 | 0 |
| 8 | cualquiera | cualquiera | cualquiera | Válido; perfil `provisioned` | `CODE_INVALID` (E) | provisioned | sin cambios | sin cambios | 0 | 0 |
| 9 | `invite_only` | `active` | ninguna | Válido, con usos | `OK` (T) | active | active | **pending** | +1 | 0 |
| 10 | `invite_only` | `active` | `removed` | Válido, con usos | `REACTIVATED_PENDING` (T), D1 | active | active | **pending** | +1 | 0 |
| 11 | `invite_only` | `active` | ninguna o `removed` | **Agotado** | `CODE_INVALID` (E) | active | active | sin cambios | 0 | 0 |
| 12 | `invite_only` | `pending`, `suspended`, `removed` o ninguna | cualquiera | Válido | `CODE_INVALID` (E) | sin cambios | sin cambios | sin cambios | 0 | 0 |
| 13 | `code_with_approval` | ninguna (o solo anonimizada) | ninguna | Válido, con usos | `OK` (T) | active | **pending** (nueva) | **pending** | +1 | **+1** |
| 14 | `code_with_approval` | `removed` (sin anonimizar) | ninguna o `removed` | Válido, con usos | `OK` / `REACTIVATED_PENDING` (T) | active | **pending** (reactivada) | **pending** | +1 | **+1** |
| 15 | `code_with_approval` | `active` | ninguna o `removed` | Válido, con usos | `OK` / `REACTIVATED_PENDING` (T) | active | active (nunca se degrada) | **pending** | +1 | 0 |
| 16 | `code_with_approval` o `code_auto` | **`pending`** | **`pending`** | Válido (agotado o no) | `ALREADY_PENDING` (I) | active | pending | pending | 0 | 0 |
| 17 | `code_with_approval` o `code_auto` | `pending` | ninguna o `removed` | Válido, con usos | `OK` / `REACTIVATED_PENDING` (T) | active | pending | **pending** (con la membresía `pending`, la inscripción no puede estar `active`) | +1 | 0 |
| 18 | `code_with_approval` o `code_auto` | `suspended` | cualquiera | Válido | `CODE_INVALID` (E) | active | suspended | sin cambios | 0 | 0 |
| 19 | `code_auto` | ninguna (o solo anonimizada) | ninguna | Válido, con usos | `OK` (T) | active | **active** (nueva) | **active** | +1 | **+1** |
| 20 | `code_auto` | `active` | ninguna | Válido, con usos | `OK` (T) | active | active | **active** | +1 | 0 |
| 21 | `code_auto` | `active` | `removed` | Válido, con usos | `REACTIVATED_PENDING` (T): reingreso de inscripción, D1 | active | active | **pending** | +1 | 0 |
| 22 | `code_auto` | **`removed`** (**membresía retirada**, X3) | ninguna o `removed` | Válido, con usos | `REACTIVATED_PENDING` (T): reingreso, X3 | active | **pending** (reactivada) | **pending** | **+1** | **+1** |
| 23 | `code_with_approval` o `code_auto` | membresía nueva necesaria (casos 13, 14, 19, 22) | — | Válido, con usos; **recuento = límite** | `ENTITLEMENT_LIMIT` (E) | active | sin cambios | sin cambios | 0 | 0 |
| 24 | ídem | ídem | — | Válido, con usos; **límite nulo** | `INTERNAL` (E) + alerta | active | sin cambios | sin cambios | 0 | 0 |
| 25 | `code_with_approval` o `code_auto` | membresía nueva necesaria | — | **Agotado** | `CODE_INVALID` (E). `max_uses` se evalúa antes que la capacidad | active | sin cambios | sin cambios | 0 | 0 |
| 26 | cualquiera | `active` | `active` | Válido; recuento = límite **o** límite nulo | `ALREADY_ENROLLED` (I): **sin consultar el límite** (D5-a, D5-b) | active | active | active | 0 | 0 |
| 27 | `code_with_approval` | **ambas retiradas** (membresía e inscripción `removed`) | `removed` | Válido, con usos | `REACTIVATED_PENDING` (T) | active | **pending** | **pending** | +1 | **+1** |

**Notas:**

- El resultado de C6 se refiere a la **inscripción**. El cambio de membresía va en `membership_status` (además de
  `enrollment_status`), así que no se pierde información.
- En **`invite_only`**, la inscripción queda **`pending`**, como hasta ahora (contrato de CON-37b en C.6). El maestro no fija el
  estado de la inscripción para este modo; se documenta como interpretación.

## B. Capacidad: rutas, bloqueos, guardia y pruebas

### B.1 Clave

- **`capacidad(org) = pocg_akey(1, 2, org)`**: R1 sub 2.
  - Se toma después de R1 C de la organización (sub 1) y antes de R2: **el orden global R1–R9 no cambia**.
  - Ninguna operación toma la capacidad de dos organizaciones.
- **Recuento**, después de HOLD:
  `SELECT count(*) FROM memberships WHERE organization_id = :org AND role = 'student' AND status IN ('active','pending') AND anonymized_at IS NULL`,
  con un índice parcial.

### B.2 Rutas que escriben membresías (todas)

| Ruta | Transición de la membresía | ¿Aumenta el recuento? | Bloqueo | Guardia que impide eludirlo | Prueba que la cubre |
|---|---|---|---|---|---|
| **M1** (interna): alta | ∅ → `active`/`pending` (estudiante) | **Sí** | R1 C org + **R1² X capacidad** (siempre que `role = student`) | INSERT de estudiante con estado contado sin `capacidad X` → **PX001** | T-CAP-M1 (A/B + carrera), V-I `I-CAP-*`, omisión `M1 sin R1²` |
| **M1**: reactivación | `removed` / `suspended` → `active`/`pending` | **Sí** | Ídem | UPDATE de estudiante de no contado a contado sin `capacidad X` → **PX001** | V-I `I-CAP-react`, D1b (ruta `M1_re`) |
| **M1**: `ALREADY_MEMBER` | Ninguna | No | Toma la clave igualmente: la decisión se toma después de HOLD | — | V-I `I-CAP-idem-full` (no falla con la capacidad completa) |
| **B5** (pública, envoltura de M1) | ∅ → `pending` | **Sí** | Igual que M1 | Igual que M1 | **T-CAP-1** (B5 frente a B5), omisión `B5 sin R1²`, **MUT-CAP-B5** |
| **C6** `code_with_approval` / `code_auto` | ∅ o `removed` → `pending`/`active` (casos 13, 14, 19, 22, 27) | **Sí** | R1 C + **R1² X** (cuando el modo no es `invite_only`) + R2 C + ranura | Ídem (INSERT / UPDATE de estudiante a contado) | **T-CAP-2** (C6 frente a B5), **T-CAP-3** (C6 frente a C6, clases distintas), omisión `C6 sin R1²`, **MUT-CAP-C6** |
| **C6** `invite_only` | Ninguna (exige `active`) | No | Sin capacidad | La guardia rechazaría cualquier escritura de membresía sin la clave | V-I (casos 9–12) |
| **B7** | `pending` → `active` | **No** (ya contaba) | R2 X, R3 X… | La regla «de no contado a contado» no aplica a `pending` → `active` | V-I `I-CAP-B7-full` (B7 funciona con la capacidad completa) |
| **C8** (aprobar) | `pending` → `active` | No | R3 X, R4 C, R7 X | Ídem | V-I `I-C8-member-pending` |
| **E8a** `ANONYMIZED` (estudiante) | → `removed` + `anonymized_at` | **Disminuye** | Sin capacidad | La guardia solo exige la clave para **entrar** en el conjunto | **T-CAP-4** (baja frente a alta al límite: nunca hay exceso) |
| **Profesor o administrador** (M1 con otro rol) | Cualquiera | No cuenta (no es estudiante) | Sin capacidad | La regla solo aplica a `role = student` | V-I `I-ROLE-*` |
| ORG_UPDATE (auxiliar) | No escribe membresías | — | R1 X | La guardia de `memberships` no aplica | — |
| Fixtures, preparación de escenarios, INT-19 | Cualquiera | — | — | Conexión de datos **sin** guardia: el análisis estático las clasifica como ARNÉS | `xaudit_static` (ninguna escritura de membresías en operaciones fuera de M1, B7, C8 y E8a) |

**Cómo se comprueba que no hay rutas alternativas:**

1. **La guardia es de denegación por defecto**, y cualquier entrada de una membresía de estudiante en el conjunto contado exige
   `capacidad X`.
2. **El análisis estático** enumera todas las sentencias `INSERT` / `UPDATE memberships` de `ops.py`. La lista esperada es: M1
   (alta y reactivación), B7, C8 y E8a. Cualquier otra se considera discrepancia.
3. **COV-audit** (`pg_locks`) comprueba en cada ruta de la tabla (incluidas las `*_re`) que se observa `R1² X` exactamente donde
   la matriz SPEC lo exige.
4. **D1b** fuerza todas las rutas de resultado de M1, B5 y C6.

### B.3 Mutaciones de capacidad (la batería debe detectarlas)

| Mutación | Qué hace | Cómo debe detectarse |
|---|---|---|
| **MUT-CAP-B5** | B5 **sin** la clave de capacidad (omite R1²) | Se ejecuta dos veces. **Con la guardia:** PX001 y bloqueo esperado ausente. **Sin la guardia** (bandera propia de la mutación): en T-CAP-1, el orden con retención deja pasar a las dos altas → recuento = límite + 1 → **V11** y la comprobación posterior fallan. Las dos detecciones son obligatorias |
| **MUT-CAP-C6** | C6 sin R1² | Ídem en T-CAP-3 |
| Omisiones COV | `M1 sin R1²`, `B5 sin R1²`, `C6 sin R1²` | Detección por la guardia (PX001), igual que las omisiones existentes |

### B.4 Bajas concurrentes

- E8a no toma la clave. Mientras no confirma, su membresía sigue contando.
- Una alta concurrente puede recibir `ENTITLEMENT_LIMIT` aunque la plaza se libere un instante después. Es un rechazo
  **conservador**.
- **Nunca hay exceso:** todas las entradas están serializadas por la clave, y un bloqueo de aviso de transacción se libera al
  confirmar. T-CAP-4 lo comprueba en los dos órdenes y en carrera, y V11 al final de cada iteración.

## C. `max_uses`

**Regla:** se consume **un** uso si y solo si C6 **crea** una inscripción o **reactiva** una inscripción `removed` (→
`pending`). En cualquier otro caso no se consume.

| Caso | ¿Consume? | Casos de §A.2 |
|---|---|---|
| Creación de inscripción (con membresía nueva, reactivada o existente) | **Sí (+1)** | 9, 13, 15, 17, 19, 20 |
| Reactivación de inscripción `removed` → `pending` | **Sí (+1)** | 10, 14, 21 |
| Reingreso con membresía retirada (X3, con o sin inscripción previa) | **Sí (+1)**, uno solo aunque cambien membresía **e** inscripción | 22, 27 |
| Idempotente (`ALREADY_ENROLLED`, `ALREADY_PENDING`) | **No**, aunque esté agotado | 1, 2, 16, 26 |
| Cualquier rechazo (`CODE_INVALID`, `ENTITLEMENT_LIMIT`, `INTERNAL`) | **No** | 3–8, 11, 12, 18, 23–25 |
| Cambio solo de membresía, sin inscripción | No existe en C6 (toda entrada por código crea o reactiva la inscripción) | — |

**Protección:**

- La comparación `use_count < max_uses` y el `UPDATE … use_count = use_count + 1` se hacen **después de HOLD**, en la misma
  transacción, **bajo R6 X** del código, que C6 ya toma.
- La guardia exige R6 X para cualquier UPDATE de `class_join_codes` (ya existe).
- **V12:** `use_count ≤ max_uses` (cuando `max_uses` no es nulo).
- **MUT-USE** (C6 sin R6) se detecta en T-USE-1 con la guardia (PX001) **y** sin la guardia (V12 y comprobación posterior).

## D. H26: verificación genérica por categoría

**Mecanismo:** en `Op.finish`, cuando el cuerpo termina y **antes** del COMMIT (la transacción y sus bloqueos siguen vigentes),
el arnés ejecuta `check_category(op, resultado)`.

1. **Escrituras propias:** se suman `n_tup_ins + n_tup_upd + n_tup_del` de `pg_stat_xact_user_tables`, que cuenta las escrituras
   **de la transacción actual**, por tabla.
   - **E:** suma 0 en todas las tablas.
   - **I:** 0, salvo las tablas declaradas como efecto secundario (`invitations` en B3/B7 `ALREADY_ENROLLED`).
   - **T:** ≥ 1 en las tablas del contrato y 0 en las demás.
2. **Postcondición declarada** por (operación, resultado), consultada en la misma transacción. Las filas están bloqueadas en X
   por la propia operación, así que el estado leído es el que se confirmará.
   - Ejemplos:
     - ARCHIVE `OK` → clase `archived`;
     - C4 `ALREADY_ASSIGNED` → `teacher_membership_id = M`;
     - TURN_END `ALREADY_COMMITTED` → turno `committed`;
     - C6 `OK` → inscripción en el estado de la tabla §A.2.
   - **I** solo exige que se cumpla el estado prometido, **no** que haya cambiado.
3. **Comprobación después del commit** (solo la mezcla): que lo confirmado coincide con lo comprobado antes del commit.

**Dónde se aplica:** en V-I (secuencial, todos los casos), en las celdas deterministas y de carrera de `rscen`/`pscen`/`capscen` y
en **la mezcla**, donde se comprueba cada operación.

**Control negativo:**

- **MUT-H26-ARCHIVE:** ARCHIVE devuelve `OK` sin escribir. Debe detectarse: el resultado T tiene 0 escrituras.
- **MUT-H26-IDEM:** C4 devuelve `OK` cuando el titular ya era M (tendría que ser `ALREADY_ASSIGNED`). También debe detectarse.

## E. F1 y CON-38

### E.1 F1 conforme al maestro (sin la excepción D-3)

Orden de evaluación después de los bloqueos (que no cambian: R1 C, R3 C, R4 C, R5 C, R7 C, después R8 X):

1. Las relaciones (organización, estudiante, clase, actividad, inscripción) existen y se corresponden. Si no → `NOT_FOUND`
   (H18, privacidad).
2. Membresía:
   - `removed`, `pending` o anonimizada → `NOT_FOUND`;
   - `suspended` → `ACCOUNT_SUSPENDED` (maestro F1).
3. Organización no activa → `ORG_UNAVAILABLE`.
4. Inscripción no `active` → `NOT_FOUND`.
5. **Clase `archived`** o actividad no `published` → **`ASSIGNMENT_UNAVAILABLE`** (maestro §9: «actividad no publicada o
   archivada, o clase archivada»).
6. Conversación, R8 X, turno `reserved` → `OK`.

**Cambios de contrato:**

- La actividad no publicada pasa de `NOT_FOUND` a `ASSIGNMENT_UNAVAILABLE`.
- La organización suspendida pasa de `NOT_FOUND` a `ORG_UNAVAILABLE`.
- Los casos N-F1 de V-I se actualizan.

### E.2 X6: la fila CON-38 de la tabla C.6 es inalcanzable con el F1 correcto. **Necesito tu decisión**

**La fila de C.6:**

- A: F1 confirma un turno y E8a da `DEFERRED(in_flight_turn)`.
- B: E8a `ANONYMIZED` y F1 `NOT_FOUND`, sin turno nuevo.

**Por qué no hay datos que la cumplan:**

- Para que F1 pueda reservar un turno necesita una inscripción **`active`** de S1 en una clase **`active`**. Eso hace **P1 ≥ 1**
  para S1, y E8a aplaza por `active_enrollment` **antes** de mirar P2.
- Así que «F1 confirma y E8a aplaza **por P2**» (A) y «E8a anonimiza mientras F1 podía tener éxito» (B) **no pueden ocurrir con
  ningún dato**.
- La protección real es precisamente P1. D-3 hacía alcanzable la fila solo porque F1 se saltaba la regla del maestro.
- **No hay forma de conservar los resultados esperados de esa fila sin conservar la desviación.** Cambiar solo los datos no basta.

**Propuesta.** Se mantiene el criterio C9-5 («cada orden coincide con la tabla C.6», 22 combinaciones). Se **corrigen los
resultados esperados de la fila CON-38**, se conservan sus dos objetivos y se mueve el aislamiento de P2 a escenarios que sí son
alcanzables:

| Escenario | Datos | Orden A | Orden B | Objetivo |
|---|---|---|---|---|
| **CON-38** (fila corregida) | S1 con inscripción `active` en K1 **archivada** (la clase se archivó después de inscribirse), con conversación y sin turnos | T2 = F1 retiene R3 C; T1 = E8a espera en R3 X. F1 → **`ASSIGNMENT_UNAVAILABLE`**, sin turno. E8a: P1 = 0 (clase archivada), P2 = 0 → **`ANONYMIZED`** | E8a retiene; F1 espera en R3. E8a **`ANONYMIZED`**; F1 relee → **`NOT_FOUND`**, sin turno | **Se conserva el orden B de C.6 tal cual** (anonimizada → F1 no crea turno). El orden A pasa a demostrar que F1 **no** abre un turno en una clase archivada. Serialización en R3 igual. V3 vacía. «E8a sin R3» sigue detectándose: en el orden A falta la espera |
| **CON-38v** (suplementaria, existente) | Turno **ya reservado** (creado cuando la clase estaba activa) y clase archivada después | — | — | P2 sin bloqueos R1–R7: variantes `pre` y `post`, sin cambios |
| **CON-38p** (suplementaria, nueva) | S1 con inscripción `active` en K1 activa y un turno `reserved` vigente | T2 = UNENROLL (R3 C) retiene; E8a espera en R3. UNENROLL `OK`; E8a: P1 = 0, **P2 = 1 → `DEFERRED(in_flight_turn)`** | E8a retiene; UNENROLL espera. E8a: P1 = 1 → `DEFERRED(active_enrollment)`; UNENROLL `OK` | **P2 bajo concurrencia**, con datos alcanzables. Mutación «E8a sin R3» |
| **CON-38q** (suplementaria, nueva) | Igual, con ARCHIVE en lugar de UNENROLL | ARCHIVE (R4 X) retiene; E8a espera en R4 C. ARCHIVE `OK`; E8a: P1 = 0, **P2 = 1 → `DEFERRED(in_flight_turn)`** | E8a retiene (R4 C); ARCHIVE espera en R4 X. E8a `DEFERRED(active_enrollment)`; ARCHIVE `OK` | P2 por archivado concurrente. Mutación «E8a sin R4» |

**Notas:**

- **Requisito de implementación:** las rutas de rechazo de F1 llegan a HOLD **después** de sus bloqueos, igual que la ruta
  `NOT_FOUND` de E8a (K-1). Sin eso, F1 no retendría R3 C en el orden A y el escenario no probaría la serialización. Es solo una
  cuestión de cuándo devuelve el resultado; no cambia ni el resultado ni los bloqueos.
- CON-38p y CON-38q van, como CON-38v, a un criterio **suplementario nuevo (V-38P)**: A/B × 200 y carrera × 10.000 por pasada.
- **No cambian las 22 combinaciones de C9-5.**
- La fila corregida de CON-38 queda documentada en `DESVIACIONES.md` como corrección del plan, con este razonamiento y la
  referencia a X4.

**Alternativa:** dejar CON-38 fuera de C9-5 y mover las tres variantes a V-38P. Reduciría C9-5 a 20 combinaciones, así que no la
recomiendo.

**Necesito tu decisión sobre X6 antes de implementar.**

### E.3 Otras pruebas afectadas por X4

| Prueba | Cambio |
|---|---|
| C9-7, celda `c3` (inanición de C3 bajo carga de F1) | La clase objetivo está archivada (C3 la desarchiva). El guion de pgbench de F1 insertaba la conversación y el turno **sin validar**. Pasa a validar como F1 (`… AND k.status = 'active'`) e inserta solo si es válido (`INSERT … SELECT … WHERE EXISTS`). **Los bloqueos y su orden no cambian** (R4 C sigue antes de la validación), así que la contención que mide C9-7 sobre R4 es la misma. Mientras la clase está archivada, la carga escribe menos: **se documenta**. Los umbrales de C9-7 no cambian |
| Mezcla | F1 sobre clases archivadas → `ASSIGNMENT_UNAVAILABLE` (añadido a los resultados permitidos de F1) |
| V-I N-F1-* | Actividad no publicada → `ASSIGNMENT_UNAVAILABLE`; organización suspendida → `ORG_UNAVAILABLE`; nuevos `N-F1-class-archived` y `N-F1-member-suspended` |
| `temporal`, `cost`, D1b | Usan K1 activa: sin cambio de resultado |

## F. Compatibilidad: contratos, escenarios, invariantes y pruebas afectadas por X1 y X4

### F.1 Contratos

| Operación | Antes | v0.3.8 |
|---|---|---|
| M1 | `target_status` ∈ {`active`, `suspended`}; `suspended` exige perfil `pending` | `target_status` ∈ {`active`, `pending`}; reglas del §2; sin `ROLE_MISMATCH`; con capacidad |
| B5 | — (se usaba M1 directamente) | Nueva (envoltura pública) |
| B7 | Exige membresía `suspended` y perfil `pending` | Exige membresía **`pending`** y perfil **`provisioned`**; los deja `active` |
| C6 | `(student, klass, code)`; siempre `invite_only` | `(profile, code[, new_id])`; tres modos; §A |
| C8 | `ENROLLMENT_INVALID` | `INVALID_STATE_TRANSITION`; activa la membresía `pending` |
| F1 | Admite clase archivada (D-3); actividad no publicada → `NOT_FOUND` | §E.1 |
| C7 | Inexistente → `CLASS_INVALID` | Inexistente o ajena → `NOT_FOUND`; archivada propia → `CLASS_ARCHIVED` |
| C1, C4 | Sin comprobar la organización del profesor | `TEACHER_INVALID` si es de otra organización; C4 `ALREADY_ASSIGNED` |
| C3, ARCHIVE | `CLASS_INVALID` / `OK` sin transición | §1 |
| TURN_END | `NOT_RESERVED` | `ALREADY_COMMITTED` / `TURN_EXPIRED` |
| E8a | — | Sin cambios de contrato |

### F.2 Escenarios y datos

Todos se reescriben **sin** referencias a `suspended` como activación pendiente ni a la excepción de F1.

| Fichero / escenario | Cambio |
|---|---|
| CON-37b (C6 frente a E8a) | Entrada `(profile, code)`, organización `invite_only`. Resultados C.6 **sin cambios** |
| CON-37e (B7 frente a E8a) | Datos: membresía `pending` + perfil `provisioned`. Resultados C.6 **sin cambios** |
| CON-38 | §E.2 (X6) |
| `s_r(b7=True)`, R-UN-B7 | Membresía `pending` + perfil `provisioned` |
| V-P | **P-B7-B5** (antes P-B7-M1s): B5 frente a B7. Orden A: B5 `OK` (`pending`), B7 `OK`. Orden B: B7 activa el perfil y B5 relee → `VALIDATION_FAILED` (perfil ya no `provisioned`). **P-B7-M1a**: sin cambios de semántica. MUT-P1 sigue igual |
| kscen K2-* | M1 con `pending` donde antes era `suspended`; MUT-K2_sin_ranura y MUT-K2_reactiva_anonimizada se conservan |
| integrity | P-M1-B5-suspended → `P-B5-pending`; N-M1-suspended-active-profile → `N-B5-active-profile`; casos `ROLE_MISMATCH` → **casos de coexistencia** (`I-ROLE-*`). Los casos N-F1 se actualizan (§E.3) |
| mix | Aprovisionamiento: perfil `provisioned` + membresía `pending`; B5 en lugar de M1_new; organizaciones con modos y límites; ORG_UPDATE con baja frecuencia |
| coverage (fixtures 152 y 177), xaudit_dynamic (recetas 276, 331, 349) | Estados nuevos; rutas nuevas: B5, C6 por modo, `*_re` |
| behaviors 93 | `suspended` ahí **es** una suspensión administrativa (prueba de relectura): no cambia |
| starvation `c3` | §E.3 |
| `fixtures.base` | Organización `invite_only`, `max_students` generoso (1.000) y códigos con `max_uses` nulo salvo en las pruebas de usos |

### F.3 Invariantes

| Id | Cambio |
|---|---|
| V7 | Por (org, usuario, rol) |
| V8 | Sin cambios (inscripción entre organizaciones o de alguien que no es estudiante) |
| **V10** | Nueva: clase cuyo profesor es de otra organización |
| **V11** | Nueva: recuento de la organización > `max_students` |
| **V12** | Nueva: `use_count > max_uses` |
| **V13** | Nueva: membresía viva **no `pending`** de un perfil `provisioned`. Un perfil sin activar solo puede tener membresías `pending` (X1). Detecta una activación parcial |
| V5 | Se comprueba también en la mezcla (§11) |

### F.4 Documentos que se actualizan

- **`DESVIACIONES.md`:**
  - D-3 se marca como **eliminada** (X4).
  - D-4 se marca como **eliminada** (X1).
  - Se añaden O-12 (resuelta por R-1), O-19 (B3 sin creación de membresía, X2) y la corrección de CON-38 (X6).
- `CLAVES_ADVISORY.md` (R1 sub 2, ranura con rol), `COBERTURA_ADVISORY.md` (reglas nuevas de la guardia) y `README.md`.
- `CIERRE_v037.md` **no se reescribe** (es histórico). `DECISIONES_v038.md` remite a él.

## 4. Protocolo de bloqueos v0.3.8 (todas las operaciones)

**Notación:** R1² = R1 sub 2 (capacidad). Ranura = R3 sub 0 (org, usuario, rol).

| Operación | Secuencia hasta HOLD | Descubrimiento sin bloqueo (justificación) |
|---|---|---|
| M1 / B5 | R1 C org → [R1² X si es estudiante] → R2 C perfil → ranura X → R3 X {viva, nueva} → [R4 C K → R7 X (K, ids)] | Membresía viva: la ranura la serializa (v0.3.6) |
| C6 | R1 C org → [R1² X → R2 C perfil → ranura X si el modo no es `invite_only`] → R3 X {viva (, nueva)} → R4 C K → R6 X código → R7 X (K, ids) | Clase del código y organización de la clase: columnas **inmutables** (la guardia rechaza cambios de identidad). Modo: leído **bajo R1 C** (cambiarlo exige R1 X). Código inexistente: solo R6 X por id → `CODE_INVALID` |
| B3 | R1 C → R3 X → R4 C → R6 X → R7 X | — |
| B7 | R2 X → R3 X → R4 C → R6 X → R7 X | — |
| C7 | R3 C → R4 C → R7 X | — |
| C8 | R3 X → R4 C → R7 X | — |
| UNENROLL | R3 C → R4 C → R7 X | — |
| F1 | R1 C → R3 C → R4 C → R5 C → R7 C → (HOLD después de R8 X) | — |
| E8a | R3 X → R4 C → R6 X → R7 X (estudiante) / R3 X → R6 X (profesor) | Sin cambios |
| C1 | R1 C → R3 C | — |
| C3, ARCHIVE, C4 | R3 C → R4 X | — |
| TURN_END | R8 X → R9 X | — |
| ORG_UPDATE | R1 X | — |

**Ausencia de ciclos:**

- Cada secuencia es estrictamente ascendente en (rango, sub).
- Dentro de un paso, `pocg_alock` ordena las claves.
- Los pasos condicionales solo **omiten** claves y nunca alteran el orden.
- La relectura de R7 en `ensure_enrollment` sigue siendo el último rango.
- Lo comprueban:
  - `static_checks` (orden global con R1²);
  - D1 (orden observado en `pg_locks`, todas las rutas);
  - la prueba deliberada de 40P01 (validez del arnés).

## 5. Traducción de códigos internos (R-3)

| Interno (M1) | B5 | C6 | Información conservada |
|---|---|---|---|
| `CREATED` | `OK` (T) | §A.2 | `membership_status` |
| `REACTIVATED` | — (B5 exige perfil `provisioned` y sin membresía previa) | §A.2 | `membership_status` |
| `ALREADY_MEMBER` | `ALREADY_MEMBER` (I) | Depende de la inscripción (§A.2) | `membership_status` |
| `PROFILE_INVALID` | `VALIDATION_FAILED` | `CODE_INVALID` | Motivo solo en el registro interno |
| `VALIDATION_FAILED` | `VALIDATION_FAILED` | — | — |
| `ORG_UNAVAILABLE` | `ORG_UNAVAILABLE` | `CODE_INVALID` (uniforme del maestro C6) | — |
| `CLASS_INVALID` | `VALIDATION_FAILED` | `CODE_INVALID` | — |
| Capacidad | `ENTITLEMENT_LIMIT` / `INTERNAL` | `ENTITLEMENT_LIMIT` / `INTERNAL` | `details.key = max_students` |
| `ROLE_MISMATCH` | **Eliminado** (R-1) | | |

**TURN_END:**

| Situación | Resultado | Categoría |
|---|---|---|
| `reserved` vigente → `committed` | `OK` | T |
| Ya `committed` | `ALREADY_COMMITTED` | I |
| `reserved` vencido, o ya `expired` | `TURN_EXPIRED` (el cliente ve `TURN_FAILED`; el turno acaba `expired` por J) | E |
| Otra conversación o turno inexistente | `NOT_FOUND` | E |

Las pruebas que llaman a **M1 directamente** (kscen, V-I, mezcla `M1_rejoin`) se declaran **pruebas del núcleo interno** y lo
dicen en su nombre. La mezcla usa B5 y C6 como rutas públicas.

## 6. Decisiones cerradas

D5-a, D5-b, D5-c, D5-d, R-1 (a), R-2, R-3, H24, H25, H26, X1 (a), X2 (a), X3 (a), X4 (b), X5, las categorías T/I/E (§1) y la regla
de consumo de usos (§C).

**Abierta:** solo **X6**.

## 7. Limitaciones explícitas de la PoC

- **B3 no crea ni reactiva membresías (X2).** Esa parte del maestro, con su capacidad, **no está implementada ni validada**.
- No hay actor ni autorización por rol (`FORBIDDEN` solo donde la PoC recibe el titular). No hay RLS.
- No hay `audit_events`: el historial de retiradas puede perderse (D4 de v0.3.7). Es un requisito obligatorio de producción.
- `max_students` es una columna de `organizations`, no el modelo de planes (cuatro tablas, excepciones, periodos).
- No se modelan B4, B6, A4, B8, `claim_nonce`, `RATE_LIMITED`, presupuesto ni consentimiento de F1, ni `dedupe_key` de F5.
- No se puede rebajar `max_students` (ORG_UPDATE no lo cambia).
- El rechazo conservador por bajas concurrentes (§B.4) es un comportamiento aceptado, no un defecto.
- La capacidad serializa las altas de estudiantes de cada organización (coste medido, sin umbral, §10).
- Todo es PostgreSQL 16 local con operaciones **de prueba**. No es Supabase ni son las funciones reales.

## 8. Desviaciones respecto al maestro que permanecen

| Id | Desviación |
|---|---|
| D-2 | `invitations.membership_id` (invitación vinculada a la membresía para los códigos de activación) |
| D-5 | Índices de infraestructura de prueba |
| O-17 | B7 devuelve `INVITATION_INVALID` (el maestro: `CODE_INVALID` / `CLAIM_EXPIRED`); no hay `claim_nonce` |
| O-19 (nueva) | B3 sin creación ni reactivación de membresías (X2) |
| O-20 (nueva) | C6 en `invite_only` deja la inscripción `pending` (el maestro no fija ese estado; se conserva el contrato de CON-37b) |
| O-21 (nueva) | Corrección de la fila CON-38 de C.6 (si apruebas X6) |
| O-22 (nueva) | ORG_UPDATE es auxiliar de prueba, no una función del maestro |
| — | TURN_END modela F5 sin `dedupe_key` |

**Desaparecen:** D-3 y D-4 (X4, X1), O-12 (R-1), O-13 a O-16 (H24 a H26, R-2) y O-18 (V5 en la mezcla).

## 9. Ficheros y contratos que cambian

| Fichero | Cambio |
|---|---|
| `sql/schema.sql` | Estados de perfil y membresía; `organizations.student_onboarding_mode` y `max_students`; `class_join_codes.max_uses`; índice único por rol; índice parcial de recuento; `pocg_akey_slot(org, usuario, rol)` |
| `sql/guard_advisory.sql` | Ranura con rol; capacidad X para entrar en el conjunto contado; R1 X para `organizations` UPDATE |
| `pocg/ops.py` | M1, B5 (nueva), C6, B3, B7, C7, C8, F1, C1, C3, C4, ARCHIVE, TURN_END, ORG_UPDATE (nueva); `final_state`; ganchos antes y después del commit; banderas de mutación nuevas |
| `pocg/verify.py` | V7 por rol; V10–V13; V5 en la mezcla; `check_category` (§D) |
| `pocg/fixtures.py` | Modo y límite por defecto; `max_uses` |
| `pocg/scenarios.py` | CON-37b/e, CON-38 (X6), V-P, kscen, `s_r`; escenarios nuevos T-CAP, T-USE, T-MODE, T-ROLE, T-ACT, B7/M1 (§11); MUT-* nuevas |
| `pocg/det.py` | Datos de CON-38v; CON-38p y CON-38q |
| `pocg/integrity.py` | Casos de §11 |
| `pocg/mix.py` | B5, C6 por modo, ORG_UPDATE, límites; V5, V10–V13 y categoría en cada operación; resultados permitidos |
| `pocg/starvation.py` | Guion F1 de `c3` (§E.3) |
| `pocg/coverage.py` | SPEC, guardia esperada, escrituras, rutas `*_re`, R1², ranura con rol, omisiones nuevas |
| `pocg/int19.py` | Corrupciones V10–V13 |
| `pocg/stages.py`, `pocg/verdict.py` | Etapas `capscen` y `x38` (V-38P); criterios V-CAP, V-USE, V-MODE, V-ROLE, V-38P, V-H26; C9-5 sin cambios |
| `pocg/behaviors.py`, `pocg/temporal.py`, `pocg/cost.py` | TURN_END (J-3/J-4), entrada de C6 (T-C6-1), celda de coste de la capacidad |
| `tools/xaudit_dynamic.py`, `tools/xaudit_static.py` | Recetas y rutas nuevas; lista de escrituras de `memberships` esperadas |
| `tools/v036_report.py` | Sin cambios de lógica (consolida lo que encuentre); se invoca sobre `results/v038` |
| `scripts/v038.sh` (nuevo) | Bloques A–D con todas las etapas, incluidas `pscen`, `capscen` y `x38` |
| Documentación | `DESVIACIONES.md`, `CLAVES_ADVISORY.md`, `COBERTURA_ADVISORY.md`, `README.md`, `DECISIONES_v038.md` (nuevo) |

**Contratos que cambian:** los de §F.1, además de la fila CON-38 (X6).

## 10. Riesgos de concurrencia pendientes

| Riesgo | Tratamiento |
|---|---|
| La clave de capacidad serializa **todas** las altas de estudiantes de una organización, incluidas las idempotentes | Celda de coste: rendimiento de B5 por organización con W = 8 y 32, con y sin la clave. **Solo medición** (no hay umbral en la especificación). E8a y C3 no la toman, así que C9-7 no debería cambiar, pero se repite completo |
| C6 descubre la clase y la organización sin bloqueo | Columnas inmutables (guardia). Código inexistente: solo R6 X |
| Bloqueos de C6 condicionados al modo | El modo se lee bajo R1 C; T-MODE-4 + MUT-MODE |
| ORG_UPDATE (R1 X) bloquea a F1, B3, M1 y C6 de esa organización (R1 C) | Es auxiliar y de baja frecuencia en la mezcla. No está en las celdas de C9-7 |
| Rechazo conservador | §B.4, T-CAP-4 |
| `pg_stat_xact_user_tables` como contador de escrituras de §D | Cuenta las escrituras de la transacción actual. Se valida con los controles MUT-H26 y con un caso positivo |
| La ranura con rol cambia las claves | COL-0 (colisiones), COV-audit y D1 con las rutas nuevas |
| Las mutaciones sin guardia (MUT-CAP, MUT-USE) escriben estados inválidos | Se ejecutan en esquemas de iteración que se vacían; nunca se mezclan con la evidencia válida |

## 11. Matriz de pruebas y mutaciones actualizada

**Se conservan** todas las etapas y mutaciones de v0.3.7 (las 22 combinaciones de C9-5, C9-1 a C9-7, V-ADV, V-K, V-R, V-P, V-I,
V-T, V-A1), con los datos adaptados de §F.2. **No se elimina ninguna mutación.**

### 11.1 Concurrencia

Órdenes A/B × 200 y carrera × 10.000 por pasada.

| Id | Escenario | Mutaciones |
|---|---|---|
| T-CAP-1 | Última plaza: B5 frente a B5 (estudiantes distintos) | MUT-CAP-B5 (con y sin guardia) |
| T-CAP-2 | Última plaza: C6 `code_auto` frente a B5 | MUT-CAP-B5, MUT-CAP-C6 |
| T-CAP-3 | Última plaza: C6 `code_with_approval` frente a C6, **clases distintas** | MUT-CAP-C6 (con y sin guardia) |
| T-CAP-4 | E8a (baja) frente a B5 al límite: nunca hay exceso | — |
| T-USE-1 | Último uso: C6 frente a C6, mismo código, estudiantes distintos | MUT-USE (con y sin guardia) |
| T-USE-2 | Reactivación que gasta el último uso frente a una alta | MUT-USE |
| T-MODE-4 | ORG_UPDATE (cambio de modo) frente a C6 | MUT-MODE (C6 sin R1) |
| T-ACT-2 | ARCHIVE frente a B3 y frente a B7 | existentes (R4) |
| T-ROLE-1 | Dos M1 del mismo usuario con roles distintos (sin espera, dos filas) y con el mismo rol (espera, una fila) | MUT-ROLE (ranura sin rol) |
| T-ROLE-2 | E8a (estudiante) frente a M1 (profesor) del mismo usuario | — |
| R-B7-E8a, R-B7-C7 | B7 frente a E8a y frente a C7 | MUT-R1, MUT-R2 |
| R-M1-UN, R-M1-C7 | M1 con `klass` frente a UNENROLL y frente a C7 | MUT-R2 |
| CON-38p, CON-38q | P2 bajo concurrencia (§E.2) | E8a sin R3, E8a sin R4 |
| V-P | P-B7-B5, P-B7-M1a | MUT-P1 |

### 11.2 Secuenciales (V-I, × 200)

- Todas comprueban el estado final completo y la categoría (§D).
- **Cobertura:**
  - casos 1–27 de §A.2;
  - §B (`I-CAP-*`);
  - §C;
  - `I-ROLE-*`;
  - B7 idempotente;
  - B7 `PROMOTED` con el estado completo;
  - M1 `ALREADY_MEMBER/PROMOTED` y `REACTIVATED/{CREATED, PROMOTED, ALREADY_ENROLLED, ALREADY_PENDING}`;
  - M1 con clase archivada, organización suspendida y `pending` con membresía existente;
  - H24, H25 y H26;
  - R-2 (C8 + membresía `pending`);
  - N-F1 (§E.3).

### 11.3 Invariantes, controles negativos y verificaciones de la mezcla

| Comprobación | Control negativo |
|---|---|
| V10, V11, V12, V13 | Corrupción en INT-19 (debe detectarse; cero hallazgos con los datos válidos) |
| V5 en la mezcla | MUT-V5-ANON (E8a devuelve `ANONYMIZED` sin anonimizar), MUT-V5-DEF (`DEFERRED` sin relación) |
| Categoría (§D) | MUT-H26-ARCHIVE, MUT-H26-IDEM |
| Capacidad, usos y modo | MUT-CAP-B5, MUT-CAP-C6, MUT-USE, MUT-MODE; omisiones `M1`/`B5`/`C6 sin R1²` en COV |
| Roles | MUT-ROLE |

### 11.4 Batería formal

- **Bloques:** A–D, en dos pasadas (semillas 1001 y 2002), todo desde **un solo commit**.
- **Después:**
  - consolidado (`--expect-commit`);
  - 15 pruebas negativas del informe;
  - D1, D1b (con las rutas nuevas), D2, D5 y D6;
  - análisis estático;
  - coste de la capacidad;
  - C9-7;
  - conciliación de unidades;
  - manifiestos SHA-256.
- No se reutiliza evidencia de `9f20376`, `a1a2e05` ni de ningún commit anterior.
