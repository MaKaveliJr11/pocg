# PoC-G v0.3.8: diseño previo a la implementación (revisión 3)

- **Base:** commit `4501b0e` (revisión 2).
- **Estado:** **no hay código modificado.** La implementación queda pendiente de tu revisión de esta versión.
- **Alcance:** PostgreSQL local. No incluye Supabase ni producción.
- **Fuentes:** maestro v0.3 (revisión 12), v0.2 y parches v0.3.1–v0.3.4.
- **Cambios respecto a la revisión 2:** están en `docs/CAMBIOS_DISENO_v038_r3.md` (contradicciones C-1 a C-20).

## Índice

- §0. Decisiones incorporadas
- §1. Modelo de estados e invariantes de coherencia
- §2. Categorías de resultado T/I/E
- §3. Membresías por rol (R-1)
- §4. B5
- §5. B7: matriz exhaustiva
- §6. C6: contrato, matriz exhaustiva y lecturas protegidas
- §7. `max_uses`
- §8. Capacidad
- §9. Otras operaciones (M1, B3, C7, C8, F1, C1, C3, C4, ARCHIVE, TURN_END, ORG_UPDATE)
- §10. Protocolo de bloqueos y guardia
- §11. CON-38 y V-38P (X6)
- §12. Compatibilidad
- §13. Verificación genérica (H26) y comprobaciones por operación
- §14. Decisiones cerradas y abiertas
- §15. Limitaciones explícitas de la PoC
- §16. Desviaciones que permanecen
- §17. Ficheros y contratos que cambian
- §18. Riesgos de concurrencia pendientes y riesgos que la PoC no demuestra
- §19. Matriz de pruebas y mutaciones

## 0. Decisiones incorporadas

| Id | Decisión |
|---|---|
| D5-a | Recuento = membresías de **estudiante** `active` o `pending`, sin anonimizar. Solo lo aumenta la **entrada** en ese conjunto. Un resultado que no aumenta el recuento nunca falla por capacidad |
| D5-b | Límite nulo al **aumentar** el recuento → `INTERNAL` (`details.reason = entitlement_not_configured`) más alerta. Nunca `ENTITLEMENT_LIMIT` |
| D5-c | Código agotado + estudiante ya inscrito → `ALREADY_ENROLLED`, sin uso. Solo después de validar autenticidad, vigencia, revocación, pertenencia y autorización (§6) |
| D5-d | B3 con la clase archivada → `INVITATION_INVALID`, invitación sin consumir. B7 activa e inscribe aunque la clase esté archivada. Esa inscripción **no** da acceso a actividades ni al chat: F1 → `ASSIGNMENT_UNAVAILABLE` |
| R-1 (a) | Unicidad `(organization_id, user_id, role)` entre las membresías vivas; desaparece `ROLE_MISMATCH` |
| R-2 | C8: `INVALID_STATE_TRANSITION` si la inscripción no está `pending`. Al aprobar, activa también la membresía `pending` |
| R-3 | M1 es interno; las operaciones públicas traducen sus códigos (§9.1). Ningún código interno es contrato público |
| H24, H25, H26 | §9 y §13 |
| X1 (a) | Perfil `provisioned`/`active`. Membresía `pending`/`active`/`suspended` (solo suspensión administrativa)/`removed`. B5 → `provisioned` + `pending`. B7 → `active` + `active` |
| X2 (a) | B3 sigue exigiendo una membresía `active`; **no** crea ni reactiva membresías. Esa parte del maestro **no está implementada ni validada** |
| X3 (a) | `code_auto` con membresía retirada → membresía `pending` + inscripción `pending`; un uso; +1 en el recuento |
| X4 (b) | F1 rechaza las clases archivadas; la excepción D-3 se elimina definitivamente |
| X5 | `ALREADY_ASSIGNED` y `ALREADY_COMMITTED` (categoría I, nunca `OK`), `INVALID_STATE_TRANSITION`, `FORBIDDEN`, `NOT_FOUND`, `CLASS_ARCHIVED`, `TURN_EXPIRED` |
| X6 (aprobada) | Fila CON-38 corregida; 22 combinaciones de C9-5; CON-38v se conserva; CON-38p y CON-38q en V-38P; dos órdenes y carreras (§11) |
| Anteriores que se conservan | v0.3.7: D1–D7, H15–H18, R7/R4 al reactivar, R2 C en M1 (D1 del cierre), `NOT_FOUND` por privacidad, resultado en el `outcome`, `audit_events` como requisito. v0.3.6: K-1, K-2 (ranura, ahora con rol), K-7, K-8, T-1 a T-3, O-1. Comprobado en el §14 |

## 1. Modelo de estados e invariantes de coherencia

| Entidad | Estados | ¿Cuenta para la capacidad? |
|---|---|---|
| Perfil | `provisioned` (creado por B5, sin activar), `active` | — |
| Membresía | `pending` (B5, o `code_with_approval`/X3), `active`, `suspended` (suspensión administrativa, A4), `removed` (con `anonymized_at`: terminal) | `pending` y `active` de **estudiante**, sin anonimizar |
| Inscripción | `pending`, `active`, `removed` | — |

**Invariantes de coherencia nuevas.** Se comprueban como V1–V12 y tienen corrupción propia en INT-19.

| Id | Enunciado | Origen |
|---|---|---|
| **V13** | Un perfil `provisioned` solo tiene membresías vivas `pending` | X1: la cuenta no está activada |
| **V14** | Una membresía `pending` no tiene inscripciones `active`; una membresía `removed` no tiene inscripciones `active` ni `pending` | Maestro: C8 activa a la vez la inscripción y la membresía `pending`; A4 «retirar a un estudiante retira sus inscripciones»; E8a retira las residuales (K-7) |

**Pregunta 2 de tu revisión: ¿puede haber una membresía retirada con una inscripción `pending`?**

**No, en ningún estado alcanzable:**

- Las únicas transiciones a `removed` son E8a (que, con P1 = 0, retira **todas** las inscripciones no retiradas, K-7) y A4 (no
  modelada; según el maestro retira las inscripciones).
- Ninguna operación crea o reactiva una inscripción de una membresía `removed` sin reactivar antes la membresía en la misma
  transacción.
- **V14 lo prohíbe.**
- **Si aparece** (datos corruptos), C6 y B7 no lo «arreglan»: devuelven `INTERNAL` (categoría E, `details.reason =
  integrity`), sin escrituras, y V14 lo detecta. Hay un caso V-I sobre datos corruptos a propósito.

## 2. Categorías de resultado T/I/E

**La categoría se refiere a la operación completa**, es decir, a cualquier entidad que modifique. El código del resultado puede
nombrar solo el componente principal (por ejemplo, la inscripción).

| Categoría | Definición | Escrituras permitidas | Postcondición comprobada |
|---|---|---|---|
| **T: transición** | Al menos una entidad cambia como promete el contrato | Exactamente las tablas del contrato de esa fila; al menos una escritura | Estado final completo = el de la fila |
| **I: idempotente** | El estado ya era el prometido | **Ninguna, en ninguna tabla** | Estado final = estado prometido = estado inicial |
| **E: sin transición** (rechazo o aplazamiento) | Rechazo, o `DEFERRED` / `NOT_ELIGIBLE` de E8a | Ninguna | Estado de las entidades afectadas sin cambios |

**Regla:** si una fila modifica cualquier entidad, es **T**. Por eso:

- B3 `ALREADY_ENROLLED` es **T**, porque consume la invitación.
- B7 **no tiene** categoría I.
- En C6, toda fila que reactiva o crea una membresía es T.

**Catálogo de categorías:**

| Operación | T | I | E |
|---|---|---|---|
| B5 | `OK` | — | `VALIDATION_FAILED`, `ORG_UNAVAILABLE`, `ENTITLEMENT_LIMIT`, `INTERNAL` |
| B7 | `OK`, `PROMOTED`, `REACTIVATED` | — | `INVITATION_INVALID`, `INTERNAL` |
| C6 | `OK`, `REACTIVATED_PENDING` | `ALREADY_ENROLLED`, `ALREADY_PENDING` | `CODE_INVALID`, `ENTITLEMENT_LIMIT`, `INTERNAL` |
| B3 | `OK`, `REACTIVATED`, `PROMOTED`, `ALREADY_ENROLLED` (invitación → `accepted`) | — | `INVITATION_INVALID`, `ORG_UNAVAILABLE` |
| C7 | `OK`, `REACTIVATED` | `ALREADY_ENROLLED`, `ALREADY_PENDING` | `NOT_FOUND`, `CLASS_ARCHIVED` |
| C8 | `OK` | — | `NOT_FOUND`, `INVALID_STATE_TRANSITION` |
| UNENROLL | `OK` | — | `NOT_FOUND`, `INVALID_STATE_TRANSITION` |
| F1 | `OK` | — | `NOT_FOUND`, `ACCOUNT_SUSPENDED`, `ORG_UNAVAILABLE`, `ASSIGNMENT_UNAVAILABLE` |
| TURN_END | `OK` | `ALREADY_COMMITTED` | `TURN_EXPIRED`, `NOT_FOUND` |
| C1 | `OK` | — | `TEACHER_INVALID` |
| C3 (desarchivar), ARCHIVE | `OK` | — | `NOT_FOUND`, `FORBIDDEN`, `TEACHER_INVALID`, `INVALID_STATE_TRANSITION` |
| C4 | `OK` | `ALREADY_ASSIGNED` | `NOT_FOUND`, `TEACHER_INVALID` |
| E8a | `ANONYMIZED` | `ALREADY_ANONYMIZED` | `DEFERRED(motivo)`, `NOT_ELIGIBLE`, `NOT_FOUND` |
| ORG_UPDATE (auxiliar) | `OK` | — | `NOT_FOUND`, `INVALID_STATE_TRANSITION` |
| M1 (interna) | `CREATED`, `REACTIVATED`, `ALREADY_MEMBER/<inscripción T>` | `ALREADY_MEMBER` (sin `klass`), `ALREADY_MEMBER/ALREADY_*` | `VALIDATION_FAILED`, `PROFILE_INVALID`, `ORG_UNAVAILABLE`, `CLASS_INVALID`, `INVALID_STATE_TRANSITION`, `ENTITLEMENT_LIMIT`, `INTERNAL` |

## 3. Membresías por rol (R-1)

| Elemento | v0.3.8 |
|---|---|
| Índice único parcial | `(organization_id, user_id, role) WHERE anonymized_at IS NULL AND user_id IS NOT NULL` |
| Ranura R3 sub 0 | `pocg_akey_slot(org, usuario, rol)` |
| V7 | Una membresía viva por (org, usuario, rol) |
| M1 | Descubre la viva de (org, usuario, rol); sin `ROLE_MISMATCH` |
| Guardia | El INSERT de `memberships` exige la ranura con rol |
| E8a | Por id de membresía; no toca las otras (T-ROLE-2) |
| B7, C8 | Solo cambian la membresía indicada (§5, `I-ROLE-B7`, `I-ROLE-C8`) |

## 4. B5 (pública, nueva)

El maestro dice: «cada cuenta… no tener perfil ni membresías previas»; crea `profiles (provisioned)` y `memberships (student,
pending)`.

- **Entrada PoC:** organización, `new_profile`, `new_id` (membresía).
- **Bloqueos:** R1 C org → R1² X capacidad → **R2 X perfil nuevo** (por id, K-1) → ranura (org, `new_profile`, student) X → R3 X
  `new_id` → HOLD.
- **Resultados:**

| Precondición (después de HOLD) | Resultado | Categoría | Escrituras | Estado final | Δcap |
|---|---|---|---|---|---|
| El perfil no existe, la organización está activa, recuento < límite | `OK` | T | `profiles` INSERT, `memberships` INSERT | perfil `provisioned`, membresía `pending` | **+1** |
| El perfil **ya existe** (reintento o cuenta real) | `VALIDATION_FAILED` | E | ninguna | sin cambios | 0 |
| Organización no activa | `ORG_UNAVAILABLE` | E | ninguna | — | 0 |
| Recuento = límite | `ENTITLEMENT_LIMIT` | E | ninguna | — | 0 |
| Límite nulo | `INTERNAL` | E | ninguna | — | 0 |

- **Consecuencias:**
  - B5 no tiene categoría I. Un reintento con el mismo perfil es E.
  - B5 nunca escribe un perfil que ya exista, así que **no puede entrar en conflicto con B7 sobre el mismo perfil**.
- **Guardia nueva:** el INSERT en `profiles` exige R2 X del id nuevo. Hasta ahora estaba denegado por defecto.

## 5. B7: matriz exhaustiva

- **Entrada PoC:** perfil P, membresía S, clase K, invitación I. La invitación es la de activación (D-2: vinculada a S y K).
- **Bloqueos:** R2 X P → R3 X S → R4 C K → R6 X I → R7 X (K, S) si existe → HOLD.
- **Validaciones** (todas antes de escribir): I existe y está `pending`, es de S y de K; S es `student`, es de P y K es de la
  organización de S.
- **Orden de evaluación:**
  1. **Relaciones.** Si fallan → `INVITATION_INVALID`.
  2. **Coherencia** (V13/V14). Si falla → `INTERNAL`.
  3. **Estado.**

| # | Perfil P | Membresía S (estudiante) | Otra membresía del usuario | Inscripción (K, S) | Invitación I | Resultado | Cat. | Escrituras permitidas | Estado final (P / S / inscripción / I / otra) |
|---|---|---|---|---|---|---|---|---|---|
| B7-1 | `provisioned` | `pending` | — | ninguna | `pending` | `OK` | T | `profiles` U, `memberships` U (S), `class_enrollments` I, `invitations` U | active / active / **active** (creada) / accepted / — |
| B7-2 | `provisioned` | `pending` | — | `pending` | `pending` | `PROMOTED` | T | `profiles` U, `memberships` U, `class_enrollments` U, `invitations` U | active / active / active / accepted |
| B7-3 | `provisioned` | `pending` | — | `removed` | `pending` | `REACTIVATED` | T | Ídem | active / active / active (D6: conserva `removed_at`) / accepted |
| B7-4 | `provisioned` | `pending` | Profesor `pending` en la misma organización, u otra organización | ninguna | `pending` | `OK` | T | Como B7-1; **ninguna** escritura sobre la otra membresía | active / active / active / accepted / **pending, sin cambios** |
| B7-5 | `provisioned` | `pending` | — | ninguna | `pending`; **clase K archivada** | `OK` (D5-d) | T | Como B7-1 | active / active / active (en clase archivada: F1 → `ASSIGNMENT_UNAVAILABLE`) / accepted |
| B7-6 | `active` | `active` | — | `active` | `accepted` (**reintento** tras un B7 confirmado) | `INVITATION_INVALID` | E | ninguna | Sin cambios |
| B7-7 | `provisioned` | `pending` | — | — | `pending`, pero B7 **no se confirmó** (reintento tras un fallo) | Como B7-1 a B7-3 | T | — | El primer intento no dejó nada; el reintento es el primero efectivo |
| B7-8 | `active` | `pending` (por ejemplo, `code_with_approval`) | — | cualquiera | `pending` | `INVITATION_INVALID` (la cuenta ya está activada; no hay activación pendiente) | E | ninguna | Sin cambios. La membresía `pending` la aprueba C8 |
| B7-9 | `active` | `active` | — | — | `pending` (incoherente: activado sin consumir) | `INVITATION_INVALID` | E | ninguna | Sin cambios |
| B7-10 | cualquiera | `removed` (anonimizada o no) | — | — | `pending` | `INVITATION_INVALID` | E | ninguna | Sin cambios |
| B7-11 | cualquiera | `suspended` | — | — | `pending` | `INVITATION_INVALID` (B7 no levanta una suspensión administrativa) | E | ninguna | Sin cambios |
| B7-12 | `provisioned` | La membresía de la invitación es de **otro rol** (profesor) | — | — | `pending` | `INVITATION_INVALID` (la activación con clase es de estudiante) | E | ninguna | Sin cambios |
| B7-13 | P ≠ usuario de S; I de otra clase u otra S; K de otra organización | — | — | — | — | `INVITATION_INVALID` (uniforme) | E | ninguna | Sin cambios |
| B7-14 | `provisioned` | `active` (**viola V13**) | — | — | `pending` | `INTERNAL` (integridad) | E | ninguna | Sin cambios; V13 lo detecta |
| B7-15 | `provisioned` | `pending` | — | `active` (**viola V14**) | `pending` | `INTERNAL` (integridad) | E | ninguna | Sin cambios; V14 lo detecta |

**Consecuencias:**

- **B7 no tiene resultado idempotente.** Su éxito exige `provisioned` + `pending`, así que siempre cambia el perfil y la
  membresía.
- El reintento después del éxito es E (`INVITATION_INVALID`, equivalente a `CODE_INVALID`/`CLAIM_EXPIRED` del maestro).
- El `ALREADY_ENROLLED` de B7 de la revisión 2 era inalcanzable (exigía violar V14) y **se elimina**.
- **Capacidad:** B7 lleva `pending` → `active`, así que Δcap = 0 y no toma la clave. Funciona con la capacidad completa y con el
  límite nulo (`I-CAP-B7`).

## 6. C6: contrato, matriz exhaustiva y lecturas protegidas

### 6.1 Contrato

- **Entrada:** perfil del actor P, código D, y `new_id` (arnés).
- La clase K se obtiene del código y la organización O, de K: son columnas inmutables, que la guardia protege frente a cambios de
  identidad.

### 6.2 Orden de evaluación (después de HOLD; cada paso solo se alcanza si pasa el anterior)

1. **Autenticidad y vigencia:** D existe, `active` (no revocado), `expires_at > t`; K existe y está `active`; O está `active`.
   Si no → `CODE_INVALID`.
2. **Actor:** P está `active`. Si no → `CODE_INVALID`.
3. **Autorización por modo:**
   - `invite_only`: exige una membresía de estudiante viva `active`.
   - `code_with_approval` y `code_auto`: rechazan `suspended`.
   - Si falla → `CODE_INVALID`.
4. **Coherencia (V14):** con la membresía `pending` y la inscripción `active`, o con la membresía `removed` y la inscripción no
   retirada → `INTERNAL` (integridad).
5. **Idempotencia:** solo cuando **no hay ningún cambio que hacer en ninguna entidad**.
   - Membresía `active` + inscripción `active` → `ALREADY_ENROLLED`.
   - Membresía `active`/`pending` + inscripción `pending` → `ALREADY_PENDING`.
   - Sin escrituras, sin uso y sin consultar `max_uses` ni el límite.
6. **`max_uses`:** si `use_count ≥ max_uses` → `CODE_INVALID`.
7. **Capacidad** (solo si la membresía entra en el conjunto contado): `ENTITLEMENT_LIMIT` o, si el límite es nulo, `INTERNAL`.
8. **Escritura:** membresía (si hace falta), inscripción, `use_count + 1`.

### 6.3 Matriz exhaustiva

- **Condiciones por defecto** (salvo que la fila diga otra cosa): D válido (existe, activo, vigente, con usos); K y O activos; P
  `active`. La membresía es la **de estudiante** de P en O.
- **Δuso** y **Δcap**: cambio de `use_count` y del recuento.
- La columna **«Escrituras»** lista las únicas tablas que se pueden escribir.

| # | Modo | Membresía | Inscripción (K, membresía) | Condición especial | Resultado | Cat. | Escrituras | Membresía final | Inscripción final | Δuso | Δcap |
|---|---|---|---|---|---|---|---|---|---|---|---|
| C6-1 | cualquiera | `active` | `active` | — | `ALREADY_ENROLLED` | I | ninguna | active | active | 0 | 0 |
| C6-2 | cualquiera | `active` | `active` | D **agotado** | `ALREADY_ENROLLED` (D5-c) | I | ninguna | active | active | 0 | 0 |
| C6-3 | cualquiera | `active` | `active` | D **revocado** | `CODE_INVALID` | E | ninguna | active | active | 0 | 0 |
| C6-4 | cualquiera | `active` | `active` | D **vencido** | `CODE_INVALID` | E | ninguna | active | active | 0 | 0 |
| C6-5 | — | cualquiera | cualquiera | D **inexistente** | `CODE_INVALID` | E | ninguna | sin cambios | sin cambios | 0 | 0 |
| C6-6 | `invite_only` | **ninguna** en O (código de otra organización) | — | — | `CODE_INVALID` | E | ninguna | — | — | 0 | 0 |
| C6-7 | cualquiera | cualquiera | cualquiera | K **archivada** u O **suspendida** | `CODE_INVALID` | E | ninguna | sin cambios | sin cambios | 0 | 0 |
| C6-8 | cualquiera | cualquiera | cualquiera | P **`provisioned`** | `CODE_INVALID` | E | ninguna | sin cambios | sin cambios | 0 | 0 |
| C6-9 | `invite_only` | `active` | ninguna | — | `OK` | T | `class_enrollments` I, `class_join_codes` U | active | **pending** | +1 | 0 |
| C6-10 | `invite_only` | `active` | `removed` | — | `REACTIVATED_PENDING` (D1) | T | `class_enrollments` U, `class_join_codes` U | active | **pending** | +1 | 0 |
| C6-11 | `invite_only` | `active` | `pending` | — | `ALREADY_PENDING` | I | ninguna | active | pending | 0 | 0 |
| C6-12 | `invite_only` | `active` | ninguna o `removed` | D **agotado** | `CODE_INVALID` | E | ninguna | active | sin cambios | 0 | 0 |
| C6-13 | `invite_only` | `pending`, `suspended`, `removed` o ninguna | cualquiera | — | `CODE_INVALID` | E | ninguna | sin cambios | sin cambios | 0 | 0 |
| C6-14 | `code_with_approval` | ninguna (o solo anonimizada) | ninguna | — | `OK` | T | `memberships` I, `class_enrollments` I, `class_join_codes` U | **pending** (nueva) | **pending** | +1 | **+1** |
| C6-15 | `code_with_approval` | **`removed`** (sin anonimizar) | ninguna o `removed` | — | `OK` (sin fila previa) / `REACTIVATED_PENDING` (fila `removed`) | T | `memberships` U, `class_enrollments` I/U, `class_join_codes` U | **pending** (reactivada) | **pending** | +1 | **+1** |
| C6-16 | `code_with_approval` o `code_auto` | `active` | `pending` | — | `ALREADY_PENDING` | I | ninguna | active | pending | 0 | 0 |
| C6-17 | `code_with_approval` | `active` | ninguna o `removed` | — | `OK` / `REACTIVATED_PENDING` | T | `class_enrollments` I/U, `class_join_codes` U | active (nunca se degrada) | **pending** | +1 | 0 |
| C6-18 | `code_with_approval` o `code_auto` | **`pending`** | **`pending`** | D agotado o no | `ALREADY_PENDING` | I | ninguna | pending | pending | 0 | 0 |
| C6-19 | `code_with_approval` o `code_auto` | **`pending`** | ninguna o `removed` | — | `OK` / `REACTIVATED_PENDING` | T | `class_enrollments` I/U, `class_join_codes` U | pending (sin cambios) | **pending** (V14: no puede ser `active`) | +1 | 0 |
| C6-20 | `code_with_approval` o `code_auto` | `suspended` | cualquiera | — | `CODE_INVALID` (el código no levanta una suspensión) | E | ninguna | suspended | sin cambios | 0 | 0 |
| C6-21 | `code_auto` | ninguna (o solo anonimizada) | ninguna | — | `OK` | T | `memberships` I, `class_enrollments` I, `class_join_codes` U | **active** (nueva) | **active** | +1 | **+1** |
| C6-22 | `code_auto` | `active` | ninguna | — | `OK` | T | `class_enrollments` I, `class_join_codes` U | active | **active** | +1 | 0 |
| C6-23 | `code_auto` | `active` | `removed` | — | `REACTIVATED_PENDING` (D1: reingreso de inscripción) | T | `class_enrollments` U, `class_join_codes` U | active | **pending** | +1 | 0 |
| C6-24 | `code_auto` | `active` | `active` | — | `ALREADY_ENROLLED` (igual que C6-1, en este modo) | I | ninguna | active | active | 0 | 0 |
| C6-25 | `code_auto` | **`removed`** (X3) | ninguna o `removed` | — | `OK` / `REACTIVATED_PENDING` | T | `memberships` U, `class_enrollments` I/U, `class_join_codes` U | **pending** (reactivada) | **pending** | **+1** | **+1** |
| C6-26 | `code_with_approval` o `code_auto` | Membresía que **entraría** en el conjunto contado (C6-14, 15, 21, 25) | — | **Recuento = límite** | `ENTITLEMENT_LIMIT` | E | ninguna | sin cambios | sin cambios | 0 | 0 |
| C6-27 | Ídem | Ídem | — | **Límite nulo** | `INTERNAL` + alerta | E | ninguna | sin cambios | sin cambios | 0 | 0 |
| C6-28 | Ídem | Ídem | — | D **agotado** | `CODE_INVALID` (`max_uses` va antes que la capacidad) | E | ninguna | sin cambios | sin cambios | 0 | 0 |
| C6-29 | cualquiera | `active` o `pending` | `active` o `pending` | Recuento = límite **o** límite nulo | `ALREADY_*` (el límite no se consulta) | I | ninguna | sin cambios | sin cambios | 0 | 0 |
| C6-30 | cualquiera | `pending` | `active` (**viola V14**) | — | `INTERNAL` (integridad) | E | ninguna | sin cambios | sin cambios | 0 | 0 |
| C6-31 | cualquiera | `removed` | `pending` o `active` (**viola V14**) | — | `INTERNAL` (integridad) | E | ninguna | sin cambios | sin cambios | 0 | 0 |

**Pregunta 3 de tu revisión: los casos 14 y 27 de la revisión 2.**

- El caso 27 (`code_with_approval`, membresía **y** inscripción `removed`) era un **subconjunto** del 14 (membresía `removed`,
  inscripción «ninguna o `removed`»).
- No había diferencia semántica: mismas escrituras, mismo estado final, mismo Δuso y Δcap.
- **Se elimina.** La subvariante (inscripción ninguna o `removed`) sigue en C6-15 como dos casos de prueba (`OK` /
  `REACTIVATED_PENDING`), referidos a la misma fila.

**Otras correcciones de la tabla:**

- El código de resultado describe la **inscripción**. El cambio de membresía va en `membership_status` (y en
  `membership_change ∈ {created, reactivated, unchanged}`), así que la información no se pierde.
- Ningún resultado I va acompañado de escrituras.

### 6.4 Lecturas de C6 y su protección

| Dato leído | Bloqueo que lo protege (en C6) | Operaciones que lo modifican | Su bloqueo obligatorio | Prueba de serialización |
|---|---|---|---|---|
| `class_join_codes.class_id`, `classes.organization_id` | **Ninguno** (descubrimiento) | Nadie: son columnas inmutables | La guardia rechaza cambios de identidad | COV-guard (cambio de identidad → PX001) |
| Estado, vigencia, `use_count` y `max_uses` del código | **R6 X** (código) | C6 (`use_count`); en la PoC no hay revocación (C5) | R6 X (guardia) | **T-USE-1**, T-USE-2 |
| Estado de la clase | **R4 C** | ARCHIVE / C3 | R4 X | **T-ACT-C6** (nueva: ARCHIVE frente a C6) |
| Estado, **modo** y `max_students` de la organización | **R1 C** | ORG_UPDATE (estado y modo; no cambia `max_students`) | **R1 X** (guardia: `organizations` UPDATE exige R1 X) | **T-MODE-4** (modo), **T-ORG-C6** (estado) |
| Estado del perfil | **R2 C** (siempre; antes solo fuera de `invite_only`) | B7 (y B5, que solo crea perfiles nuevos) | R2 X | **P-B7-C6** (V-P) |
| Membresía viva de (O, P, student) | **Ranura X** (siempre) + R3 X por id | M1/B5 (ranura X + R3 X), B7, C8, E8a (R3 X) | Ranura (INSERT) y R3 X (UPDATE), en la guardia | CON-37b (E8a), **R-C6-C8** (nueva), **R-C6-M1** (nueva: mismo usuario, mismo rol), T-CAP-2 |
| Inscripción (K, membresía) | R7 X (descubierta antes de HOLD, `ensure_enrollment` relee) | UNENROLL, C8, C7, B3, B7, E8a | R7 X (UPDATE); R3 + R4 (INSERT) | R-UN-C6, R-RE-C6B3 (existentes) |
| Recuento de capacidad | **R1² X** | Altas: M1, B5, C6. Bajas: E8a | R1² X (guardia) para entrar; las bajas no lo necesitan | T-CAP-1 a T-CAP-5 |

**El modo no puede cambiar entre su lectura y la decisión:**

1. C6 obtiene R1 C de O **antes** de leer el modo. La lectura es una sentencia posterior a la concesión del bloqueo; con READ
   COMMITTED, cada sentencia toma una instantánea nueva, así que ve todo lo confirmado antes de la concesión.
2. Toda escritura de `organizations` exige R1 X: lo comprueba la guardia, y ORG_UPDATE es la única ruta.
3. R1 X es incompatible con R1 C, que C6 retiene hasta su COMMIT (bloqueo de aviso de transacción).
4. Por tanto, ningún cambio de modo se confirma entre la lectura y el COMMIT de C6. C6 lee el modo **una sola vez**, y esa
   decisión (qué bloqueos toma y qué escribe) se confirma con el modo vigente.

**T-MODE-4** lo demuestra en tres partes:

- **Orden A:** ORG_UPDATE retiene R1 X; C6 debe observarse esperando en R1 y aplicar el modo **nuevo**.
- **Orden B:** C6 retiene; ORG_UPDATE debe esperar, y C6 aplica el modo **antiguo**.
- **Carrera:** el orden de *commit* tiene que ser coherente con el modo aplicado.

**MUT-MODE** (C6 sin R1) debe detectarse por la espera ausente y por el resultado o el orden de *commit*.

## 7. `max_uses`

**Regla única:** C6 consume **exactamente un uso** si y solo si **crea** la inscripción o la **reactiva** desde `removed`.

| Situación | Filas de §6.3 | ¿Consume? |
|---|---|---|
| Creación de inscripción con membresía existente, sin cambio de membresía | C6-9, 17, 19, 22 | Sí, 1 |
| Creación de inscripción con membresía nueva | C6-14, 21 | Sí, 1 |
| Reactivación de inscripción (`removed` → `pending`) | C6-10, 17, 19, 23 | Sí, 1 |
| Reingreso con membresía retirada (la membresía y la inscripción cambian) | C6-15, 25 | Sí, **1** (no 2) |
| Idempotente | C6-1, 2, 11, 16, 18, 24, 29 | **No**, aunque esté agotado |
| Rechazo o integridad | C6-3–8, 12, 13, 20, 26–28, 30, 31 | **No** |
| Cambio solo de membresía sin crear ni reactivar la inscripción | No existe: toda fila que cambia la membresía crea o reactiva la inscripción | — |

**Protección:**

- La comparación y el `UPDATE … use_count = use_count + 1` ocurren después de HOLD, **bajo R6 X**, en la misma transacción que la
  inscripción.
- **V12:** `use_count ≤ max_uses`.
- **MUT-USE** (C6 sin R6) se ejecuta **con** guardia (PX001) y **sin** guardia (V12 y comprobación posterior en T-USE-1).

## 8. Capacidad

### 8.1 Clave y recuento

- **Clave:** `capacidad(O) = pocg_akey(1, 2, O)` (R1 sub 2), entre R1 C de la organización y R2.
- **Recuento:** se cuenta **después** de HOLD, con índice parcial:
  `count(*) WHERE organization_id = O AND role = 'student' AND status IN ('active','pending') AND anonymized_at IS NULL`.

### 8.2 Todas las transiciones de membresía y su efecto

| Transición (estudiante) | Ruta(s) | Δcap | Bloqueo | Guardia | Prueba |
|---|---|---|---|---|---|
| ∅ → `pending` | B5; C6-14 | +1 | R1² X | INSERT de estudiante contado sin R1² X → PX001 | T-CAP-1, T-CAP-3, `I-CAP-B5` |
| ∅ → `active` | C6-21; M1 (`target active`) | +1 | R1² X | Ídem | T-CAP-2, `I-CAP-auto` |
| **`removed` → `pending`** | C6-15, C6-25 (X3); M1 (`target pending`) | +1 | R1² X | UPDATE de no contado a contado sin R1² X → PX001 | `I-CAP-react-pending`, D1b |
| **`removed` → `active`** | M1 (`target active`; reactivación administrativa del núcleo) | +1 | R1² X | Ídem | `I-CAP-react-active` |
| **`suspended` → `active`** | M1 (`target active`: levanta la suspensión) | +1 | R1² X | Ídem | `I-CAP-susp-active` (al límite → `ENTITLEMENT_LIMIT`; por debajo → `REACTIVATED`) |
| `suspended` → `pending` | M1 (`target pending`) | +1 | R1² X | Ídem | `I-CAP-susp-pending` |
| **Anonimizada** | Nunca se reactiva (terminal). Una membresía **nueva** del mismo usuario es ∅ → contado | +1 (nueva) | R1² X | INSERT | `I-CAP-anon` (con la capacidad completa, E8a libera una plaza y la siguiente alta pasa) |
| `pending` → `active` | B7, C8 | 0 | — | No aplica (los dos estados cuentan) | `I-CAP-B7`, `I-CAP-C8` (al límite y con límite nulo) |
| `active`/`pending` → `removed` + anonimizada | E8a | −1 | — (las bajas no toman la clave) | — | T-CAP-4 |
| `active` → `suspended` / `removed` | A4 (no modelada) | −1 | — | — | — |
| Profesor o administrador | M1 con otro rol | 0 | — | La regla solo aplica a `role = student` | `I-ROLE-*` |

### 8.3 Casos que pediste comprobar

| Caso | Diseño | Prueba |
|---|---|---|
| `suspended` → `active` | +1; exige R1² X y no supera el límite | `I-CAP-susp-active` + omisión `M1 sin R1²` |
| `removed` → `active` | +1 (solo por M1) | `I-CAP-react-active` |
| `removed` → `pending` | +1 (C6 con X3 o aprobación, M1) | `I-CAP-react-pending`, C6-15, C6-25 |
| Anonimizada | Terminal; la nueva cuenta +1; la baja −1 | `I-CAP-anon`, T-CAP-4 |
| Idempotencia con la capacidad completa | C6-29, M1 `ALREADY_MEMBER`, B7, C8: nunca rechazan por capacidad ni por límite nulo | `I-CAP-idem-full`, `I-CAP-idem-null`, `I-CAP-B7`, `I-CAP-C8` |
| Baja concurrente con alta | E8a sin clave: rechazo conservador posible, **exceso imposible** | **T-CAP-4** (A/B + carrera) |
| Altas simultáneas en clases distintas de la misma organización | Serializadas por R1² (clave por organización, no por clase) | **T-CAP-3** (C6 frente a C6, K1/K3) y **T-CAP-5** (M1 con `klass` K1 frente a C6 en K3) |

### 8.4 V11 después de cada operación relevante

- **En las etapas `capscen`, `rscen`, `pscen` y `x38`, y en V-I,** cada operación que escribe membresías o códigos (B5, C6, M1,
  B7, C8, E8a) ejecuta **dos** comprobaciones:
  - **antes del commit**, en su transacción y con sus bloqueos: «recuento ≤ límite» y «`use_count ≤ max_uses`»;
  - **después del commit**, en la misma sesión: V11, V12, V13 y V14 de su organización.
- **En carrera,** esto ocurre después de **cada** commit, no solo al final de la iteración.
- **En la mezcla,** lo mismo para cada operación de esas clases, además de V1–V14 al final de cada ejecución.
- **Detección de las mutaciones:** MUT-CAP-* sin guardia debe fallar ya en la comprobación posterior al commit de la segunda alta.

### 8.5 Mutaciones de capacidad

| Mutación | Ejecución | Detección obligatoria |
|---|---|---|
| **MUT-CAP-B5** (B5 sin R1²) | T-CAP-1 y T-CAP-4, con guardia y sin guardia | Con guardia: PX001 y espera ausente. Sin guardia: V11 posterior al commit y comprobación previa al commit (recuento > límite) |
| **MUT-CAP-C6** (C6 sin R1²) | T-CAP-2 y T-CAP-3, con guardia y sin guardia | Ídem |
| Omisiones COV `M1`/`B5`/`C6 sin R1²` | Celdas de omisión | PX001 |

## 9. Otras operaciones

### 9.1 M1 (núcleo interno)

- **Bloqueos:** R1 C → [R1² X si es estudiante] → R2 C → ranura (org, usuario, rol) X → R3 X {viva, nueva} → [R4 C K → R7 X] →
  HOLD.
- **Reglas sobre el perfil:**
  - `target active` exige el perfil `active`;
  - `target pending` admite `provisioned` o `active`;
  - con el perfil `provisioned`, solo `pending`.

| Membresía viva de (org, usuario, rol) | `target` | Resultado | Cat. | Δcap (estudiante) |
|---|---|---|---|---|
| ninguna o anonimizada | `active` / `pending` | `CREATED` | T | +1 |
| `removed` | `active` / `pending` | `REACTIVATED` | T | +1 |
| `suspended` | `active` / `pending` | `REACTIVATED` | T | +1 |
| `active` | cualquiera | `ALREADY_MEMBER` (nunca degrada) | I | 0 |
| `pending` | cualquiera | `ALREADY_MEMBER` (`membership_status = pending`; M1 nunca activa: eso es de B7 o C8) | I | 0 |

**Con `klass`** (solo estudiante):

- La membresía **final** debe estar `active`. Si queda `pending` (viva `pending`), el resultado es `INVALID_STATE_TRANSITION`
  (E, sin escrituras); si no, se crearía una inscripción que viola V14.
- Con `klass` y `target pending` → `VALIDATION_FAILED`.
- El resultado compuesto es `MEMBRESÍA/INSCRIPCIÓN`. Su categoría es T si cualquiera de las dos partes cambia, e I solo si las
  dos son idempotentes.

**Traducción de M1 en las operaciones públicas** (B3 no usa M1, X2):

| M1 | B5 | C6 |
|---|---|---|
| `CREATED` | `OK` | según §6.3 |
| `REACTIVATED` | — (B5 exige perfil nuevo) | según §6.3 |
| `ALREADY_MEMBER` | — (imposible: perfil nuevo) | según §6.3 |
| `PROFILE_INVALID` | `VALIDATION_FAILED` | `CODE_INVALID` |
| `ORG_UNAVAILABLE` | `ORG_UNAVAILABLE` | `CODE_INVALID` |
| `CLASS_INVALID` | — (B5 sin clase en la PoC) | `CODE_INVALID` |
| capacidad / límite nulo | `ENTITLEMENT_LIMIT` / `INTERNAL` | `ENTITLEMENT_LIMIT` / `INTERNAL` |

### 9.2 Resto

| Operación | Cambios en v0.3.8 |
|---|---|
| B3 (X2) | Exige un estudiante `active`. **Comprueba la organización activa** (`ORG_UNAVAILABLE`) y **la clase activa** (`INVITATION_INVALID`, sin consumir la invitación). Transiciones de inscripción como en v0.3.7; **todas sus filas de éxito son T** (la invitación pasa a `accepted`) |
| C7 (H24) | Orden: membresía de estudiante `active` de la organización de K; si no, o si K no existe o es ajena → `NOT_FOUND`. K archivada de la **misma** organización → `CLASS_ARCHIVED`. Después, transiciones de v0.3.7 (D2). Inexistente, ajena activa y ajena archivada dan **el mismo** `NOT_FOUND` |
| C8 (R-2) | Exige que la inscripción sea de (K, S) (`NOT_FOUND`) y esté `pending` (si no → `INVALID_STATE_TRANSITION`). Exige S de estudiante `active` **o `pending`**. Aprueba: inscripción → `active` y, si S está `pending`, S → `active`. Δcap = 0 |
| F1 (X4) | Relaciones → `NOT_FOUND`. Membresía `pending`/`removed` → `NOT_FOUND`; `suspended` → `ACCOUNT_SUSPENDED`. Organización no activa → `ORG_UNAVAILABLE`. Inscripción no activa → `NOT_FOUND`. **Clase archivada** o actividad no publicada → `ASSIGNMENT_UNAVAILABLE`. Las rutas de rechazo llegan a HOLD **después** de los bloqueos, como la ruta `NOT_FOUND` de E8a |
| C1 (H25) | Profesor `active`, de rol profesor **y de la organización** → si no, `TEACHER_INVALID` |
| C4 (H25, H26) | K inexistente o de otra organización → `NOT_FOUND`. Profesor no válido o de otra organización → `TEACHER_INVALID`. Si M ya es el titular → `ALREADY_ASSIGNED` (I). Si no → `OK` (T) |
| C3, ARCHIVE (H26) | K inexistente o ajena → `NOT_FOUND`. T no titular → `FORBIDDEN`. T no `active` → `TEACHER_INVALID`. Ya en el estado pedido → `INVALID_STATE_TRANSITION`. Si no → `OK` |
| TURN_END (X5) | `OK` (T), `ALREADY_COMMITTED` (I), `TURN_EXPIRED` (E: vencido, en `reserved` o ya `expired`), `NOT_FOUND` |
| ORG_UPDATE (auxiliar) | R1 X; cambia el estado y/o el modo. Si ya está en ese estado → `INVALID_STATE_TRANSITION`. **No cambia `max_students`** |
| E8a | Sin cambios de contrato |

## 10. Protocolo de bloqueos y guardia

**Notación:** R1² = R1 sub 2 (capacidad). Ranura = R3 sub 0 (org, usuario, rol).

| Operación | Secuencia hasta HOLD |
|---|---|
| B5 | R1 C → R1² X → R2 X (perfil nuevo) → ranura X → R3 X (`new_id`) |
| M1 | R1 C → [R1² X] → R2 C → ranura X → R3 X {viva, nueva} → [R4 C → R7 X] |
| C6 | R1 C → [R1² X si el modo no es `invite_only`] → **R2 C (siempre)** → **ranura X (siempre)** → R3 X {viva (, nueva)} → R4 C → R6 X → R7 X (K, ids). Con un código inexistente: solo R6 X por id → `CODE_INVALID` |
| B3 | R1 C → R3 X → R4 C → R6 X → R7 X |
| B7 | R2 X → R3 X → R4 C → R6 X → R7 X |
| C7 | R3 C → R4 C → R7 X |
| C8 | R3 X → R4 C → R7 X |
| UNENROLL | R3 C → R4 C → R7 X |
| F1 | R1 C → R3 C → R4 C → R5 C → R7 C → [R8 X] → HOLD |
| E8a | Sin cambios |
| C1 | R1 C → R3 C |
| C3, ARCHIVE, C4 | R3 C → R4 X |
| TURN_END | R8 X → R9 X |
| ORG_UPDATE | R1 X |

**Ausencia de ciclos:** todas las secuencias son estrictamente ascendentes en (rango, sub), y los pasos condicionales solo omiten
claves. Lo comprueban `static_checks`, D1 (orden en `pg_locks`, todas las rutas) y la prueba deliberada de 40P01.

**Guardia** (cambios; sigue siendo de denegación por defecto):

| Tabla y operación | Exige |
|---|---|
| `profiles` INSERT (**nuevo**) | R2 X del id nuevo |
| `profiles` UPDATE | R2 X (sin cambios) |
| `memberships` INSERT | R1 org, R2 perfil, **ranura (org, usuario, rol) X**, R3 X id nuevo; **si es estudiante en estado contado: R1² X** |
| `memberships` UPDATE | R3 X; **si es estudiante y pasa de no contado a contado: R1² X**; sin cambio de identidad ni de rol |
| `organizations` UPDATE (**nuevo**) | R1 X |
| `class_join_codes` UPDATE | R6 X (sin cambios) |
| `class_enrollments` | Sin cambios (v0.3.7) |

## 11. CON-38 y V-38P (X6, aprobada)

| Escenario | Datos | Orden A | Orden B | Criterio |
|---|---|---|---|---|
| **CON-38** (fila corregida) | S1 con inscripción `active` en K1, **archivada después** de inscribirse; conversación; sin turnos | F1 retiene R3 C (llega a HOLD con su rechazo); E8a espera en R3 X. F1 → `ASSIGNMENT_UNAVAILABLE`, sin turno. E8a: P1 = 0, P2 = 0 → `ANONYMIZED` (K-7 retira la residual) | E8a retiene; F1 espera en R3. E8a `ANONYMIZED`; F1 relee → `NOT_FOUND`, **sin turno** (igual que la tabla C.6) | C9-5 (22 combinaciones) y C9-1 |
| **CON-38v** | Turno `reserved` ya existente, clase archivada después | Variantes `pre` y `post` (sin cambios) | | Como hasta ahora |
| **CON-38p** | Inscripción `active` en K1 activa y un turno `reserved` vigente | UNENROLL retiene; E8a espera en R3. UNENROLL `OK`; E8a: P1 = 0, **P2 = 1 → `DEFERRED(in_flight_turn)`** | E8a retiene; UNENROLL espera. E8a `DEFERRED(active_enrollment)`; UNENROLL `OK` | **V-38P**: A/B × 200, carrera × 10.000. Mutación E8a sin R3 |
| **CON-38q** | Igual, con ARCHIVE | ARCHIVE retiene R4 X; E8a espera en R4 C. ARCHIVE `OK`; E8a **`DEFERRED(in_flight_turn)`** | E8a retiene; ARCHIVE espera. E8a `DEFERRED(active_enrollment)`; ARCHIVE `OK` | V-38P. Mutación E8a sin R4 |

- **CON-38 en los dos órdenes:** «E8a sin R3» sigue detectándose, porque en el orden A falta la espera.
- **V3 vacía** en los cuatro escenarios.
- **C9-7, celda `c3`:** el guion de F1 valida la clase activa e inserta solo si es válido. Los bloqueos y su orden no cambian. La
  carga escribe menos mientras la clase está archivada, y eso se documenta.

## 12. Compatibilidad

### 12.1 Escenarios y datos (sin referencias a los estados anteriores ni a la excepción de F1)

| Escenario | Cambio | Resultados |
|---|---|---|
| CON-37b (C6 frente a E8a) | `C6(profile, code)`, organización `invite_only` | Tabla C.6 sin cambios (A: `DEFERRED(pending_enrollment)`, `OK`; B: `ANONYMIZED`, `CODE_INVALID`) |
| CON-37e (B7 frente a E8a) | Membresía `pending` + perfil `provisioned`, sin inscripción | Sin cambios (A: `DEFERRED(active_enrollment)`, `OK`; B: `ANONYMIZED`, `INVITATION_INVALID`) |
| CON-38 | §11 | Fila corregida (X6) |
| **R-UN-B7** | v0.3.7 usaba membresía `suspended` + inscripción **`active`**, que viola V14. Pasa a membresía `pending` + perfil `provisioned` + inscripción **`pending`** | A (B7 primero): B7 `PROMOTED`, UNENROLL `OK`. B (UNENROLL primero): UNENROLL `OK`, B7 `REACTIVATED` |
| `s_r(b7=True)` | `pending` + `provisioned` | — |
| **V-P** | **P-B7-M1a** (sin cambios: M1 `active` exige perfil `active`). **P-B7-C6** (nueva; sustituye a P-B7-M1s, que dependía de `suspended`): C6 `code_with_approval` en O2 de un usuario `provisioned`, frente a B7, que activa el perfil. A (C6 primero): `CODE_INVALID`, B7 `OK`. B (B7 primero): B7 `OK`, C6 `OK` (membresía `pending` en O2) | MUT-P1 (M1 sin R2) y **MUT-P2** (C6 sin R2) |
| kscen K2-* | `pending` donde antes había `suspended` como activación | Sin cambios; MUT-K2_* se conservan |
| integrity | `P-M1-B5-suspended` → `P-B5-ok` (B5 crea perfil y membresía); `N-M1-suspended-active-profile` → `N-B5-profile-exists`; casos `ROLE_MISMATCH` → `I-ROLE-*`; N-F1 actualizados | — |
| mix | Aprovisionamiento con **B5**; B7 sobre perfiles `provisioned`; C6 por modo; ORG_UPDATE | Resultados permitidos actualizados |
| coverage, xaudit_dynamic | Datos con estados nuevos; rutas B5, C6 por modo, `*_re` | — |
| behaviors 93 | `suspended` ahí es suspensión administrativa (prueba de relectura) | Sin cambios |
| `fixtures.base` | Organización `invite_only`, `max_students` = 1.000, `max_uses` nulo por defecto | — |

### 12.2 Invariantes

- **Se conservan:** V1–V4, V6, V8 y V9.
- **V7:** por (org, usuario, rol).
- **Nuevas:** V10 (profesor de otra organización), V11 (recuento > límite), V12 (`use_count > max_uses`), V13 y V14 (§1).
- **V5:** también en la mezcla (§13).

### 12.3 Documentos

- **`DESVIACIONES.md`:**
  - D-3 y D-4 quedan **eliminadas**.
  - O-12 a O-16 y O-18 quedan **resueltas**.
  - Se añaden O-19 (X2), O-20 (estado de la inscripción en `invite_only`), O-21 (fila CON-38, X6) y O-22 (ORG_UPDATE).
- `CLAVES_ADVISORY.md`, `COBERTURA_ADVISORY.md`, `README.md` y `DECISIONES_v038.md` (nuevo).
- `CIERRE_v037.md` es histórico y no se reescribe.

## 13. Verificación genérica (H26) y comprobaciones por operación

**Antes del commit** (en `Op.finish`, cuando termina el cuerpo, en la misma transacción):

1. **Escrituras propias por tabla** (`pg_stat_xact_user_tables`): I y E → 0 en todas las tablas; T → exactamente las tablas de la
   fila del contrato, con al menos una escritura.
2. **Postcondición** de la fila. Las entidades están bloqueadas en X por la operación, así que lo leído es lo que se confirma.
3. Para las altas: recuento ≤ límite y `use_count ≤ max_uses`.
4. **V5**, solo E8a en la mezcla:
   - `DEFERRED(active/pending_enrollment)`: la relación existe; está protegida por R7 X y R4 C de E8a.
   - `DEFERRED(in_flight_turn)`: existe un turno de M con `expires_at > t` que no está `released`. M está bajo R3 X, así que F1 no
     puede crear turnos de M durante E8a.

**Después del commit:**

- V5: `ANONYMIZED` ⇒ `anonymized_at` no nulo y estado `removed`; `DEFERRED` ⇒ `anonymized_at` nulo.
- V11–V14 de la organización.

**Dónde se aplica:** V-I, celdas de `rscen`, `pscen`, `capscen` y `x38`, y **cada operación de la mezcla**.

**Controles negativos** (todos deben detectarse):

| Mutación | Qué simula |
|---|---|
| MUT-H26-ARCHIVE | `OK` sin escribir |
| MUT-H26-IDEM | C4 devuelve `OK` cuando ya era titular |
| MUT-H26-IDEMW | C6 devuelve `ALREADY_PENDING` **escribiendo** (I con escrituras) |
| MUT-V5-ANON | E8a dice `ANONYMIZED` sin anonimizar |
| MUT-V5-DEF | E8a dice `DEFERRED` sin la relación |

## 14. Decisiones cerradas y abiertas

**Cerradas:** D5-a a D5-d, R-1 a R-3, H24 a H26, X1 a X6, categorías T/I/E (§2), regla de usos (§7), V13 y V14 (§1), B5 sin
perfil previo (§4), tablas de B7 (§5) y C6 (§6).

**Conservación de decisiones anteriores.** Verifiqué cada una contra esta revisión:

| Decisión | Estado en v0.3.8 |
|---|---|
| v0.3.7 D1 (C6 `removed` → `pending` gasta uso; idempotente sin uso) | §6.3 y §7 |
| D2 (C7) | §9.2 |
| D3 (B3/B7 dejan la inscripción `active`) | B3 sin cambios; B7-1 a B7-3. La única fila de B7 que caía fuera (`ALREADY_ENROLLED`) era inalcanzable |
| D4 (M1 `klass` con membresía activa) | §9.1. Nuevo: con membresía `pending` → `INVALID_STATE_TRANSITION` por V14 |
| D5 (M1: sin cambio de rol; `klass` solo estudiante; excepción B5) | El cambio de rol es imposible por R-1; `klass` solo estudiante; la excepción B5 la sustituye la B5 pública (§4) |
| D6 (sin `audit_events`) | Se conserva la limitación |
| D7 (UNENROLL) | Sin cambios |
| H15–H18 | Sin cambios; F1 se amplía (§9.2) |
| R7/R4 al reactivar | Sin cambios |
| Cierre D1 (R2 C de M1, V-P) | V-P con P-B7-M1a + P-B7-C6 |
| Cierre D2 (privacidad) | Se amplía con H24 |
| Cierre D3 (catálogo, resultado en el `outcome`) | Categorías §2 |
| Cierre D4 (`audit_events` obligatorio en producción) | §15 |
| v0.3.6: K-1, K-2, K-7, K-8, T-1 a T-3, O-1 | Sin cambios; la ranura de K-2 incluye el rol |

**Abiertas:** **ninguna de diseño.** La implementación queda pendiente de tu autorización.

## 15. Limitaciones explícitas de la PoC

- **B3 no crea ni reactiva membresías (X2).** Esa parte del maestro, con su capacidad, **no está implementada ni validada**.
- No hay actor ni autorización por rol, ni RLS. `FORBIDDEN` solo donde la PoC recibe el titular.
- No hay `audit_events`: el historial de retiradas se puede perder. Es obligatorio en producción.
- `max_students` es una columna, no el modelo de planes. No se puede rebajar (ORG_UPDATE no lo cambia).
- No se modelan A4, B4, B6, B8, C5 (revocación de códigos), `claim_nonce`, `RATE_LIMITED`, presupuesto ni consentimiento de F1,
  ni `dedupe_key` de F5.
- **El rechazo conservador por bajas concurrentes** es un comportamiento aceptado.
- **Las alertas** (D5-b) se registran en el resultado; no hay sistema de alertas.
- Todo es PostgreSQL 16 local con operaciones de prueba.

## 16. Desviaciones que permanecen

| Id | Desviación |
|---|---|
| D-2 | `invitations.membership_id` |
| D-5 | Índices de infraestructura de prueba |
| O-17 | B7: `INVITATION_INVALID` en lugar de `CODE_INVALID`/`CLAIM_EXPIRED`; sin `claim_nonce` |
| O-19 | B3 sin creación de membresía (X2) |
| O-20 | C6 `invite_only` deja la inscripción `pending` (el maestro no lo fija) |
| O-21 | Fila CON-38 de C.6 corregida (X6) |
| O-22 | ORG_UPDATE auxiliar |
| O-23 | `INTERNAL` por integridad (V13/V14) en B7 y C6: el maestro no define el tratamiento de estados corruptos |

## 17. Ficheros y contratos que cambian

| Fichero | Cambio |
|---|---|
| `sql/schema.sql` | Estados; `student_onboarding_mode` y `max_students`; `max_uses`; índice único por rol; índice de recuento; ranura con rol |
| `sql/guard_advisory.sql` | §10 |
| `pocg/ops.py` | B5 y ORG_UPDATE (nuevas); M1, C6, B3, B7, C7, C8, F1, C1, C3, C4, ARCHIVE, TURN_END; `final_state`; ganchos antes y después del commit; banderas de mutación |
| `pocg/verify.py` | V7; V10–V14; V5 en la mezcla; `check_category` |
| `pocg/fixtures.py` | Modo, límite y `max_uses` |
| `pocg/scenarios.py` | §12.1; escenarios T-CAP, T-USE, T-MODE, T-ORG-C6, T-ACT, T-ROLE, R-C6-C8, R-C6-M1, R-B7-*, R-M1-*; MUT-* nuevas |
| `pocg/det.py` | Datos de CON-38v; CON-38p y CON-38q |
| `pocg/integrity.py` | Casos de §19.2 |
| `pocg/mix.py` | B5, C6 por modo, ORG_UPDATE, límites, comprobaciones por operación |
| `pocg/starvation.py` | Guion F1 de `c3` |
| `pocg/coverage.py` | SPEC, guardia esperada, escrituras, rutas, R1², ranura, omisiones |
| `pocg/int19.py` | Corrupciones V10–V14 |
| `pocg/stages.py`, `pocg/verdict.py` | Etapas `capscen` y `x38`; criterios V-CAP, V-USE, V-MODE, V-ROLE, V-38P, V-H26; **C9-1 a C9-7 sin cambios de definición** |
| `pocg/behaviors.py`, `pocg/temporal.py`, `pocg/cost.py` | TURN_END, entrada de C6, celda de coste |
| `tools/xaudit_dynamic.py`, `tools/xaudit_static.py` | Recetas, rutas, escrituras de `memberships` esperadas (M1, B5, B7, C8, E8a) y de `profiles` (B5, B7) |
| `scripts/v038.sh` (nuevo) | Bloques A–D con todas las etapas |
| Documentación | §12.3 |

**Contratos que cambian:** B5 (nueva), B7, C6, C7, C8, F1, C1, C3, C4, ARCHIVE, TURN_END, M1 (interno), ORG_UPDATE (nueva) y la
fila CON-38.

## 18. Riesgos

### 18.1 Riesgos de concurrencia que la PoC sí ejercita, con su tratamiento

| Riesgo | Tratamiento |
|---|---|
| R1² serializa todas las altas de estudiantes de una organización, incluidas las idempotentes de M1 y C6 | Celda de coste (W = 8 y 32, con y sin la clave), solo medición. C9-7 completo |
| C6 toma más bloqueos (R2 C y ranura siempre) | Mismo orden global; D1 y la omisión de cada nuevo paso |
| ORG_UPDATE (R1 X) bloquea a F1, B3, B5, M1 y C6 de esa organización | Baja frecuencia en la mezcla; fuera de las celdas C9-7 |
| Rechazos conservadores | T-CAP-4 |
| Mutaciones sin guardia escriben estados inválidos | Esquemas de iteración que se vacían; registros separados |

### 18.2 Riesgos que la PoC **no** demuestra

- **Comportamiento con funciones reales.** No se prueban `SECURITY DEFINER`, RLS, roles de Supabase, el *pooler* en modo
  transacción (los bloqueos de aviso de transacción deben funcionar; no comprobado) ni la latencia de red.
- **El coste de la capacidad en producción:** organizaciones grandes, altas en lote de B5 y contención real.
- **La parte de B3 que crea membresías (X2)** y su capacidad.
- **El modelo de planes real** (`effective_entitlement`, excepciones, cambios de plan, rebajar el límite).
- **A4** (suspender, retirar, reactivar) y sus efectos en la capacidad y en las inscripciones (V14 lo exige; no se ejercita).
- **Colisiones de claves de 56 bits a escala.** COL-0 prueba la detección y los empates, no la probabilidad con millones de
  recursos.
- **Trazabilidad (`audit_events`), alertas, límite de tasa y `claim_nonce`.**
- **Relojes:** el instante efectivo es `clock_timestamp()` de un solo servidor.

## 19. Matriz de pruebas y mutaciones

**Se conservan** todas las etapas, criterios y mutaciones de v0.3.7, con los datos de §12.1. **No se elimina ninguna mutación.**

### 19.1 Concurrencia

Órdenes A/B × 200 y carrera × 10.000 por pasada. En todas, comprobaciones antes y después de **cada** commit (§8.4).

| Id | Escenario | Mutaciones |
|---|---|---|
| T-CAP-1 | B5 frente a B5 (última plaza) | MUT-CAP-B5 (con y sin guardia) |
| T-CAP-2 | C6 `code_auto` frente a B5 (última plaza) | MUT-CAP-C6, MUT-CAP-B5 |
| T-CAP-3 | C6 frente a C6, `code_with_approval`, **clases K1 y K3** | MUT-CAP-C6 (con y sin guardia) |
| T-CAP-4 | E8a (baja) frente a B5 al límite | MUT-CAP-B5 |
| T-CAP-5 | M1 con `klass` K1 frente a C6 en K3 (rutas y clases distintas) | MUT-CAP-C6 |
| T-USE-1 | C6 frente a C6, mismo código (último uso) | MUT-USE (con y sin guardia) |
| T-USE-2 | Reactivación (C6-10) que gasta el último uso frente a un alta (C6-9) | MUT-USE |
| T-MODE-4 | ORG_UPDATE (modo) frente a C6 | MUT-MODE |
| T-ORG-C6 | ORG_UPDATE (suspender) frente a C6 | MUT-MODE |
| T-ACT-C6, T-ACT-B3, T-ACT-B7 | ARCHIVE frente a C6, B3 y B7 | Omisión de R4 (existente) |
| T-ROLE-1 | M1 frente a M1, mismo usuario: roles distintos (sin espera, dos filas) y el mismo rol (espera, una fila) | MUT-ROLE |
| T-ROLE-2 | E8a (estudiante) frente a M1 (profesor) del mismo usuario | — |
| R-C6-C8 | C6 frente a C8 sobre la misma membresía `pending` | MUT-R2 |
| R-C6-M1 | C6 `code_with_approval` frente a M1, mismo usuario y rol (ranura) | MUT-K2_sin_ranura |
| R-UN-B7 (rehecho), R-B7-E8a, R-B7-C7 | §12.1; B7 frente a E8a y frente a C7 | MUT-R1, MUT-R2 |
| R-M1-UN, R-M1-C7 | M1 `klass` frente a UNENROLL y frente a C7 | MUT-R2 |
| CON-38p, CON-38q | §11 | E8a sin R3, E8a sin R4 |
| V-P | P-B7-M1a, P-B7-C6 | MUT-P1, MUT-P2 |
| Existentes | CON-36 a CON-40, K1/K2, R-* de v0.3.7 | Todas las existentes |

### 19.2 Secuenciales (V-I, × 200)

Cada caso comprueba el **estado final completo** y la **categoría** (§13).

| Grupo | Casos |
|---|---|
| C6 | C6-1 a C6-31 (C6-15, C6-17, C6-19 y C6-25 con sus dos subvariantes) |
| B7 | B7-1 a B7-15 |
| B5 | Las 5 filas de §4 |
| Capacidad | Todas las filas de §8.2 y §8.3 |
| Usos | Todas las filas de §7 |
| M1 | Las 5 filas de §9.1, con `klass`: `ALREADY_MEMBER/PROMOTED`, `REACTIVATED/{CREATED, PROMOTED, ALREADY_ENROLLED, ALREADY_PENDING}`, membresía `pending` + `klass` → `INVALID_STATE_TRANSITION`, clase archivada, organización suspendida |
| Roles | `I-ROLE-*` (coexistencia, transiciones de un rol sin efecto en el otro, B7, C8, E8a) |
| Resto | C7 (H24), C1/C4 (H25), C3/ARCHIVE/C4/TURN_END (H26, X5), C8 (R-2), B3 (organización y clase), F1 (§9.2), datos corruptos (C6-30, C6-31, B7-14, B7-15) |

### 19.3 Invariantes y controles negativos

| Comprobación | Control |
|---|---|
| V10–V14 | Corrupción propia en INT-19 (detectada; cero hallazgos con los datos válidos) |
| V5 en la mezcla, categorías | MUT-V5-ANON, MUT-V5-DEF, MUT-H26-ARCHIVE, MUT-H26-IDEM, MUT-H26-IDEMW |
| Capacidad, usos, modo, perfil, roles | MUT-CAP-B5, MUT-CAP-C6, MUT-USE, MUT-MODE, MUT-P2, MUT-ROLE; omisiones COV de R1², R2 de C6 y ranura de C6 |

### 19.4 Batería formal

- **Bloques:** A–D, dos pasadas (1001 y 2002), un solo commit.
- **Después:**
  - consolidado con `--expect-commit`;
  - pruebas negativas del informe;
  - D1, D1b, D2, D5 y D6;
  - análisis estático;
  - coste de la capacidad;
  - C9-7;
  - conciliación de unidades;
  - manifiestos SHA-256.
- Ninguna evidencia anterior cuenta.
