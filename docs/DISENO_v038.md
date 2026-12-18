# PoC-G v0.3.8: diseño previo a la implementación (revisión 7)

- **Base:** revisión 6 (`scratchpad/v038r6/DISENO_v038.md`, sin modificar) y la auditoría independiente de la revisión 6.
- **Commit base:** `bbfeaee`, sin modificar. Esta revisión está fuera del repositorio.
- **Código, SQL y pruebas:** ninguno modificado ni ejecutado. Todo el SQL de este documento es **de referencia propuesto, no
  ejecutado ni aplicado**.
- **Alcance:** PostgreSQL 16 local. No incluye Supabase ni producción.
- **Cambios desde la revisión 6:** están en `CAMBIOS_DISENO_v038_r7.md`. Revisión **correctiva**: solo cambian las secciones
  afectadas por la auditoría (§0, §1, §6.2, §7.2, §7.3, §12.2 a §12.5, §13, §16, §17, §18, §19, §20, §21, §22).
- **Convención de esta revisión:**
  - **[Código]** = hecho comprobado leyendo `bbfeaee`, con fichero y línea.
  - **[Doc PG]** = afirmación tomada de la documentación de PostgreSQL, **no** comprobada empíricamente.
  - **[Diseño]** = propuesta de diseño.
  - **[Pendiente]** = requiere una prueba empírica o tu decisión.
- **Ninguna decisión DR5-1/2/3 ni DR6-1/2/3 se declara cerrada** por estar mejor documentada.

## Índice

- §0. Decisiones
- §1. Modelo de estados e invariantes
- §2. Categorías T/I/E
- §3. Membresías por rol
- §4. B5
- §5. Invitaciones: validez en la PoC
- §6. B7 (incluye la propiedad de preservación de V13: prevención, detección y reparación)
- §7. C6
- §8. `max_uses`
- §9. Capacidad
- §10. C8
- §11. Otras operaciones
- §12. Protocolo de bloqueos, guardia, restricciones permanentes, roles, inyección, `user_id` nulo y aislamiento
- §13. Preservación de V13 y V14 en todas las operaciones
- §14. CON-38 y V-38P
- §15. Compatibilidad (escenarios, datos, mezcla)
- §16. Verificación genérica y comprobaciones por operación
- §17. Coherencia: decisiones anteriores y revisión de impacto
- §18. Limitaciones y desviaciones
- §19. Ficheros, contratos y riesgos
- §20. Decisiones: aprobadas, pendientes, requisitos de implementación y pruebas empíricas
- §21. Contradicciones abiertas
- §22. Matriz de pruebas y mutaciones

## 0. Decisiones y requisitos generales

| Id | Decisión | Estado |
|---|---|---|
| D5-a a D5-d, R-1 a R-3, H24–H26, X1–X6 | Sin cambios | Aprobadas |
| DA-1 a DA-7 | §20 | Aprobadas (sin cambios en esta revisión, §17.1) |
| DR5-1 | `code_auto` conserva lo `pending` (§7.1). **Sin cambio de comportamiento**; se corrige el contrato público (§2, §7.3) | Pendiente de tu aprobación tras la auditoría |
| DR5-2 | V13 con **dos mecanismos separados** (§12.2): restricción permanente T-V13-1/T-V13-2 (integridad) y guardia G-V13a/b/c (coordinación) | Pendiente; reformulada según E-1 y E-2 |
| DR5-3 | Comprobación global de B7, con su alcance acotado a la **corrupción previa** (§6.2) | Pendiente; reformulada según E-3 |
| **DR6-1** | **Separación de roles** de PostgreSQL (§12.3). Es condición necesaria para que T-V13-1/2 no se puedan eludir con el rol de operaciones | Nueva, por aprobar |
| **DR6-2** | **READ COMMITTED** es requisito del protocolo para toda transacción de operación (§12.4) | Nueva, por aprobar (formaliza lo que el código ya hace) |
| **DR6-3** | Inyección de corrupción de prueba solo con un rol privilegiado separado (`pocg_fixture`), con `session_replication_role = replica` explícito (§12.3) | Pendiente. **Sin cambio silencioso:** la revisión 7 **recomienda** la variante DR6-3b (§12.3.3), que tú decides |
| **DR6-3b** | Variante recomendada de DR6-3: `pocg_fixture` (fixtures y reinicio, **sin** `replica`) separado de `pocg_inject` (solo inyección, con `replica`) (§12.3.3) | Nueva, por aprobar |
| **DR7-1** | Auditoría V13 del **estado inicial** (V13-INI) al comienzo de cada batería, etapa, escenario e iteración, y auditoría completa al final (§16) | Nueva, por aprobar |
| **DR7-2** | Membresías con `user_id` nulo: fuera de V13 por definición; se **aceptan como limitación declarada de la PoC**, con la restricción T-MEM-NULL como alternativa (§12.3.4) | Nueva, por aprobar |

**Requisito general del protocolo (DR6-2):** toda transacción de operación se ejecuta en READ COMMITTED.

- La abre explícitamente con `BEGIN ISOLATION LEVEL READ COMMITTED` como **primera sentencia de la transacción**, antes de
  cualquier consulta o escritura (incluido el descubrimiento previo a los bloqueos). [Código] Ya es así en `bbfeaee`:
  `Op.start` (`ops.py:205`) ejecuta el BEGIN antes que `pg_current_xact_id()` (`ops.py:206`) y antes de crear el generador del
  cuerpo; la conexión es `autocommit=True` (`db.py:15`), así que lo anterior al BEGIN no pertenece a la transacción.
- La conexión fija `default_transaction_isolation = read committed` (`db.py:10`; `pg_start.sh`).
- La comprobación previa al commit verifica `current_setting('transaction_isolation') = 'read committed'` (§16).
- Las razones y las operaciones afectadas están en §12.4.

## 1. Modelo de estados e invariantes

| Entidad | Estados en la PoC v0.3.8 | Columna real (`bbfeaee`) | Cambio de v0.3.8 sobre `bbfeaee` |
|---|---|---|---|
| Perfil | `provisioned`, `active`. Única transición: `provisioned` → `active` (B7) | `profiles.account_status` (CHECK `pending`/`active`) | `pending` se renombra a `provisioned` (X1) |
| Membresía | `pending`, `active`, `suspended` (ninguna operación modelada la escribe), `removed` (solo E8a, siempre con `anonymized_at`) | `memberships.status` (CHECK `active`/`suspended`/`removed`), `anonymized_at`, `user_id REFERENCES profiles(id)` (anulable) | Se añade `pending` (X1) |
| Inscripción | `pending`, `active`, `removed` | `class_enrollments.status` | — |
| Invitación | `pending`, `accepted`, `revoked`; `expires_at NOT NULL` | `invitations.status` (`pending`/`accepted`) | DA-2 |
| Código | `active`, `revoked`; `expires_at`; `use_count`; `max_uses` | `class_join_codes` (sin `max_uses`) | DA-4 |

**Invariantes:**

- V1–V4, V6, V8 y V9: sin cambios.
- V7: por rol.
- V10, V11 y V12: sin cambios respecto a la revisión 5.
- **V13 (sin cambios, estricta):** un perfil `provisioned` solo tiene membresías **vivas** (`anonymized_at IS NULL`) en estado
  `pending`.
  - **Alcance exacto (sin cambiar la definición):** V13 cuantifica sobre **perfiles**. Una membresía con `user_id` nulo no
    pertenece a ningún perfil, así que **V13 no dice nada de ella**: una membresía viva `active` con `user_id` nulo **no** viola
    V13. Que el rol de operaciones pueda crearla es una cuestión distinta (§12.3.4, DR7-2).
- **V14:** sin cambios.
- **V5:** condición sobre el resultado de E8a.

**Terminología** (H de la auditoría, §C.1), usada así en todo el documento:

- **viva** ≡ `anonymized_at IS NULL`;
- **no `pending`** ≡ `status <> 'pending'`;
- **prohibida bajo un perfil `provisioned`** ≡ `user_id` no nulo ∧ viva ∧ no `pending`. Incluye `active`, `suspended` y `removed`
  sin anonimizar.

**Cómo se protege V13** (detalle en §6.2 y §12):

| Mecanismo | Qué hace | Depende de `pocg.guard` | Detalle |
|---|---|---|---|
| **T-V13-1, T-V13-2** (restricción permanente) | **Prevención:** impiden que una escritura **introduzca una violación nueva** (propiedad de preservación, §6.2.2). **No detectan ni reparan** la corrupción preexistente: solo se ejecutan sobre las filas que se escriben | **No** | §12.2 |
| **R2 + G-V13a/b/c** (guardia) | Coordinan las operaciones del protocolo (linealizabilidad de sus decisiones) y comprueban que se poseen los bloqueos. G-V13c comprueba además el valor, de forma redundante con T-V13-2 | Sí | §12.1 |
| **Comprobación global de B7** | **Detección acotada:** corrupción previa **del perfil P de esa B7**. B7 responde `INTERNAL` sin escribir; **no repara** | No | §6.2.3 |
| **V13-INI** (auditoría inicial, DR7-1) | **Detección:** comprueba que cada batería, etapa, escenario e iteración **empieza limpia** (o con exactamente la corrupción inyectada); si no, ARNÉS INVÁLIDO | No | §16 |
| **V13** (auditoría posterior) | **Detección:** después de cada commit relevante (perfil afectado) y al final de cada etapa (todos los perfiles) | No | §16 |
| **Reparación** | **Ningún mecanismo del diseño repara** la corrupción preexistente. Solo desaparece por el reinicio del esquema entre iteraciones o por una escritura que deje la fila fuera del conjunto prohibido (por ejemplo, la anonimización de E8a) | — | §6.2.2 |

## 2. Categorías T/I/E

| Categoría | Definición | Escrituras permitidas | Postcondición |
|---|---|---|---|
| T | Al menos una entidad cambia como promete el contrato | Exactamente las tablas de la fila del contrato; al menos una | Estado final de la fila |
| I | El estado ya era el prometido | **Ninguna** | Estado prometido = inicial |
| E | Rechazo, o `DEFERRED`/`NOT_ELIGIBLE` | Ninguna | Sin cambios |

**Regla:** si una fila modifica cualquier entidad, es T.

| Operación | T | I | E |
|---|---|---|---|
| B5 | `OK` | — | `VALIDATION_FAILED`, `ORG_UNAVAILABLE`, `ENTITLEMENT_LIMIT`, `INTERNAL` |
| B7 | `OK`, `PROMOTED`, `REACTIVATED` | — | `INVITATION_INVALID`, `ORG_UNAVAILABLE` (DA-3), `INTERNAL` |
| C6 | `OK`, `REACTIVATED_PENDING` (+ `membership_status`, `enrollment_status`, `membership_change`) | `ALREADY_ENROLLED`, `ALREADY_PENDING` (+ `membership_status`, `enrollment_status`) | `CODE_INVALID`, `ENTITLEMENT_LIMIT`, `INTERNAL` |
| B3 | `OK`, `REACTIVATED`, `PROMOTED`, `ALREADY_ENROLLED` (consume la invitación) | — | `INVITATION_INVALID`, `ORG_UNAVAILABLE` |
| C7 | `OK`, `REACTIVATED` | `ALREADY_ENROLLED`, `ALREADY_PENDING` | `NOT_FOUND`, `CLASS_ARCHIVED` |
| C8 | `OK` | — | `NOT_FOUND`, `INVALID_STATE_TRANSITION` |
| UNENROLL | `OK` | — | `NOT_FOUND`, `INVALID_STATE_TRANSITION` |
| F1 | `OK` | — | `NOT_FOUND`, `ACCOUNT_SUSPENDED`, `ORG_UNAVAILABLE`, `ASSIGNMENT_UNAVAILABLE` |
| TURN_END | `OK` | `ALREADY_COMMITTED` | `TURN_EXPIRED`, `NOT_FOUND` |
| C1 | `OK` | — | `TEACHER_INVALID` |
| C3, ARCHIVE | `OK` | — | `NOT_FOUND`, `FORBIDDEN`, `TEACHER_INVALID`, `INVALID_STATE_TRANSITION` |
| C4 | `OK` | `ALREADY_ASSIGNED` | `NOT_FOUND`, `TEACHER_INVALID` |
| E8a | `ANONYMIZED` | `ALREADY_ANONYMIZED` | `DEFERRED(motivo)`, `NOT_ELIGIBLE`, `NOT_FOUND` |
| ORG_UPDATE (auxiliar) | `OK` | — | `NOT_FOUND`, `INVALID_STATE_TRANSITION` |
| REVOKE_INV (auxiliar, B2) (DA-2) | `OK` | — | `NOT_FOUND`, `INVALID_STATE_TRANSITION` |
| REVOKE_CODE (auxiliar, C5 revocar) (DA-5) | `OK` | — | `NOT_FOUND`, `INVALID_STATE_TRANSITION` |
| M1 (interna) | `CREATED`, `REACTIVATED`, `ALREADY_MEMBER/<inscripción T>` | `ALREADY_MEMBER`, `ALREADY_MEMBER/ALREADY_*` | `VALIDATION_FAILED`, `PROFILE_INVALID`, `ORG_UNAVAILABLE`, `CLASS_INVALID`, `INVALID_STATE_TRANSITION`, `ENTITLEMENT_LIMIT`, `INTERNAL` |

**Contrato de respuesta de C6 (H-1, normativo).**

- En **todo** resultado T o I de C6, `membership_status` y `enrollment_status` son **obligatorios** y contienen el estado
  **persistido**: el que confirma la transacción, comprobado en §16.
- `membership_change` (`created` / `reactivated` / `unchanged`) es obligatorio en los resultados T.
- **Estos campos comunican estados; no son una autorización.** El acceso efectivo a la clase (actividades, chat) lo decide F1 con
  todas sus condiciones: relaciones, membresía `active`, organización `active`, inscripción `active`, clase no archivada y
  actividad publicada (§11.2), y en producción también RLS, presupuesto y consentimiento.
- «Inscripción `active`» **no** significa «acceso garantizado».
- El código de resultado (`OK`, …) **no** indica por sí solo el estado: `OK` puede dejar la inscripción `active` (U1, U7) o
  `pending` (I1, A1, A2, A4, A7, U4).

## 3. Membresías por rol (R-1)

Sin cambios respecto a la revisión 3:

- índice único `(organization_id, user_id, role)` entre las vivas;
- ranura `pocg_akey_slot(org, usuario, rol)`;
- V7 por rol;
- sin `ROLE_MISMATCH`;
- E8a, B7 y C8 solo tocan la membresía indicada.

## 4. B5

- **Entrada:** organización, perfil nuevo, membresía nueva.
- **Bloqueos:** R1 C → R1² X → R2 X (perfil nuevo, por id) → ranura X → R3 X → HOLD.
- **Resultados:**

| Precondición | Resultado | Cat. | Escrituras | Estado final | Δcap |
|---|---|---|---|---|---|
| Perfil inexistente, organización activa, recuento < límite | `OK` | T | `profiles` I, `memberships` I | `provisioned` / `pending` | +1 |
| El perfil ya existe (reintento o cuenta real) | `VALIDATION_FAILED` | E | — | sin cambios | 0 |
| Organización no activa | `ORG_UNAVAILABLE` | E | — | — | 0 |
| Recuento = límite / límite nulo | `ENTITLEMENT_LIMIT` / `INTERNAL` | E | — | — | 0 |

## 5. Invitaciones: validez en la PoC

| Condición del maestro (v0.2 §3.5, B2, B3, B7) | ¿Existe en el esquema actual de la PoC? | v0.3.8 |
|---|---|---|
| Inexistente | Sí (no hay fila) | `INVITATION_INVALID` |
| **Consumida** (`accepted`) | **Sí** | `INVITATION_INVALID` |
| **Revocada** (`revoked`, B2) | **No** | **(DA-2)** Se añade `revoked` y la operación auxiliar **REVOKE_INV** (B2: `pending` → `revoked`, R6 X). Revocada → `INVITATION_INVALID` |
| **Vencida** (`expires_at`, obligatorio en el maestro) | **No** | **(DA-2)** Se añade `expires_at NOT NULL`. Vencida = `expires_at <= t`, con t el instante efectivo tomado **después del último bloqueo** (como T-2) → `INVITATION_INVALID`. **No** se añade el estado `expired` del barrido (el maestro lo usa en un job que no se modela); el vencimiento se evalúa siempre por fecha |
| `claiming` + `claim_nonce` (B6) | No | **No se modela** (O-17). B7 trabaja directamente sobre `pending` |
| De otra organización | Sí: la clase de la invitación es de otra organización que la membresía | `INVITATION_INVALID` |
| De otra clase u otra membresía | Sí | `INVITATION_INVALID` |
| Rol de la invitación | La PoC no tiene `invited_role`: el rol es el de la membresía vinculada (D-2) | — |

**Uniformidad:** todas las causas dan el mismo error público (`INVITATION_INVALID`), siguiendo el maestro B3 («respuesta única
para inexistente, vencida, usada o ajena»). La operación registra un **motivo interno** (`reason`), que **no es contrato público**.
Las pruebas lo usan para comprobar cada causa por separado.

**Si rechazas DA-2:** las filas «vencida» y «revocada» quedan como **no modeladas** (limitación) y no se prueban. No se simulan con
otro estado.

## 6. B7

- **Entrada:** perfil P, membresía S, clase K, invitación I (vinculada a S y K, D-2).
- **Bloqueos:** R1 C de la organización de S (DA-3) → R2 X P → R3 X S → R4 C K → R6 X I → R7 X (K, S) si existe → HOLD.
  - La organización de S se descubre sin bloqueo: `memberships.organization_id` es inmutable (guardia).
- **Sin bloqueos nuevos en la revisión 5.**

### 6.1 Orden de evaluación

Se evalúa después de HOLD, con t el instante efectivo.

1. **Invitación:** existe, `pending` (no `accepted` ni `revoked`), `expires_at > t`, es de S y de K. Si no → `INVITATION_INVALID`
   (motivos internos: `missing`, `consumed`, `revoked`, `expired`, `mismatch`).
2. **Relaciones:** S es de estudiante, `S.user_id = P`, K es de la organización de S. Si no → `INVITATION_INVALID` (`mismatch`).
3. **Organización:** `active`. Si no → `ORG_UNAVAILABLE` (DA-3).
4. **Estado de la cuenta:**
   - P `provisioned` y S `pending` → seguir.
   - P `active` y S en cualquier estado → `INVITATION_INVALID` (`not_pending_activation`).
   - P `provisioned` con S **sin anonimizar** en `active`, `suspended` o `removed` → `INTERNAL` (V13 en la propia S).
   - P `provisioned` con S **anonimizada** → `INVITATION_INVALID` (`not_pending_activation`): una membresía anonimizada no
     está viva y no viola V13.
5. **V13 global (nuevo en la revisión 5):** si existe **cualquier otra** membresía de P, sin anonimizar y **no** `pending` (en
   cualquier organización o rol) → `INTERNAL` (`details.reason = integrity_v13`), sin escrituras.
6. **V14:** S `pending` con la inscripción (K, S) `active` → `INTERNAL`.
7. **Clase archivada:** no se rechaza (D5-d; única excepción).
8. **Escritura:** P → `active`, S → `active`, I → `accepted`, inscripción → `active` (crea, promueve o reactiva).

### 6.2 V13 y B7: protección permanente, coordinación y detección

#### 6.2.1 Qué protege cada mecanismo

| Pregunta | Respuesta |
|---|---|
| ¿Qué **impide** que una escritura **introduzca una violación nueva** de V13? | **T-V13-1 y T-V13-2** (§12.2): disparadores permanentes, independientes de `pocg.guard`, que el rol de operaciones no podrá desactivar ni sustituir **una vez implementada y probada DR6-1** (§12.3). **No** eliminan ni detectan una violación que ya existía |
| ¿Qué hace que las **decisiones** de B7, C8, M1 y C6 sobre el perfil sean linealizables? | **R2** (B7 lo toma en X; C8, M1 y C6, en C) y la **guardia** G-V13c, que **comprueba** (no adquiere) que la transacción posee R2 antes de escribir |
| ¿Qué hace la consulta global de B7? | **Detecta corrupción previa del perfil P de esa B7**, es decir, filas prohibidas de P que ya estaban confirmadas al empezar la consulta. **No impide** escrituras concurrentes y **no repara** |
| ¿Qué garantiza que una batería o una etapa empiece sin corrupción? | **V13-INI** (DR7-1, §16): auditoría completa antes de la primera operación. Sin ella, la propiedad de preservación no dice nada sobre el estado final |
| ¿Qué repara la corrupción preexistente? | **Nada en este diseño.** Ni los disparadores ni la guardia ni B7 la reparan |

#### 6.2.2 Demostración de V13: propiedad de preservación

**Corrección de la revisión 7 (auditoría).** La revisión 6 afirmaba que «ninguna transacción de `pocg_app` puede confirmar un
estado que viole V13». **Es falso** con corrupción previa:

- **Contraejemplo:** el estado inicial ya contiene P `provisioned` y una membresía M de P viva y `active`. Una transacción de
  `pocg_app` modifica otra entidad (por ejemplo, la inscripción de otro estudiante) sin escribir ni P ni M.
- T-V13-1 y T-V13-2 son disparadores de fila: **solo se ejecutan sobre las filas que se escriben**. No se ejecutan sobre M ni
  sobre P.
- La transacción confirma y el estado confirmado **sigue violando V13**.

Por eso la demostración se reformula como una **propiedad de preservación** (no introducir violaciones nuevas) y se separan tres
cosas distintas:

| Aspecto | ¿Lo cubre el diseño? | Mecanismo |
|---|---|---|
| 1. **Prevención** de violaciones nuevas | **Sí**, bajo las hipótesis H1–H5 (teorema de abajo). **Diseño; no demostrado empíricamente** | T-V13-1, T-V13-2 |
| 2. **Detección** de corrupción preexistente | **Sí**, en su alcance | V13-INI y la auditoría posterior (§16): todos los perfiles. Consulta global de B7 (§6.2.3): solo el perfil de esa B7 |
| 3. **Reparación** de corrupción preexistente | **No.** Los disparadores **no** reparan; tampoco la guardia ni B7 | Reinicio del esquema entre iteraciones. Una escritura legítima que saque la fila del conjunto prohibido (anonimización de E8a) la elimina, pero eso no es una garantía del diseño |

**Notación.** Para un estado confirmado σ, sea **Viol(σ)** el conjunto de pares (P, M) tales que M es una membresía de σ con
`user_id = P`, viva y no `pending`, y P no está `active` en σ (incluye P inexistente, que solo puede darse con `replica`). V13
se cumple en σ si y solo si Viol(σ) = ∅.

**Hipótesis del modelo** (§12.3):

- **H1.** Las escrituras de la transacción las hace `pocg_app` o `pocg_fixture` **sin** `replica`. Ninguno es propietario ni
  superusuario, ni miembro de un rol que lo sea. `pocg_app` no puede activar `session_replication_role = replica`. `pocg_fixture`
  tampoco con DR6-3b; con DR6-3 sí puede, y entonces solo cumplen H1 sus transacciones que **no** lo activan. **[Pendiente]** Hoy
  (`bbfeaee`) esto es **falso**: `pocg_test` es propietario (§12.3). Depende de DR6-1 y de sus pruebas.
- **H2.** T-V13-1 y T-V13-2 están instalados y **habilitados** (`tgenabled = 'O'`) durante toda la transacción, y ninguna sesión
  con capacidad para desactivarlos actúa en paralelo (comprobación `own-*` de INT-V13-perm, §22.2).
- **H3.** `pocg_app` no tiene DELETE ni TRUNCATE sobre `profiles` ni sobre `memberships`.
- **H4.** Los identificadores de perfil son inmutables (T-V13-1).
- **H5 (nueva).** `pocg_fixture` **no borra ni recrea perfiles mientras haya operaciones en curso**: los reinicios (`truncate()`)
  se hacen entre iteraciones, sin operaciones abiertas. Hace falta por el caso «borrado y recreado» del lema 3. **[Pendiente]**
  Hay que comprobarlo en el arnés al implementar; en `bbfeaee`, `mix.py:146-149` escribe fixtures **durante** la mezcla, pero
  solo inserta perfiles nuevos, no borra.
- **H6.** Las operaciones cumplen DR6-2 (READ COMMITTED). **La prevención no depende de H6**; la linealizabilidad sí (§12.4).

**Lema 1 (monotonía del perfil).** Bajo las hipótesis, `account_status` de un perfil **existente** solo puede cambiar de
`provisioned` a `active`.

- T-V13-1 rechaza en **todo** UPDATE de `profiles` cualquier `NEW.account_status = 'provisioned'` con un `OLD` distinto de
  `provisioned`.
- T-V13-1 rechaza también cualquier cambio de `id`.
- El CHECK solo admite `provisioned` y `active` (X1).
- `INSERT … ON CONFLICT DO UPDATE` y `MERGE` ejecutan los disparadores BEFORE UPDATE de fila.
- Así, el único UPDATE de estado posible es `provisioned` → `active`, y una vez `active`, el perfil no puede volver.
- **Condición:** el lema solo vale para una **misma fila**. Borrar el perfil y volver a crearlo con el mismo id (lema 2) queda
  fuera de su alcance.

**Lema 2 (no hay recreación).**

- `pocg_app` no puede borrar perfiles: no tiene DELETE ni TRUNCATE (§12.3), y además la guardia deniega DELETE.
- Los roles que sí pueden borrar (`pocg_fixture`, el propietario, el superusuario) **no pueden borrar** un perfil que tenga
  membresías: la clave foránea `memberships.user_id → profiles.id` es NO ACTION y se comprueba al final de la sentencia, también
  sin guardia y en modo `origin`.
- Por tanto, un perfil con membresías **confirmadas** no desaparece ni se recrea para el rol de operaciones.
- **Límite del lema:** la clave foránea protege las membresías **confirmadas**. Una membresía **sin confirmar** no impide que otra
  transacción borre el perfil; de eso se ocupa H5 (ver la última fila del lema 3).

**Lema 3 (T-V13-2 nunca permite una fila prohibida).** Sea W una escritura (INSERT o UPDATE) de una membresía cuya fila `NEW`
tiene `user_id = P`, está viva y no está `pending`. T-V13-2 lee `account_status` de P con una sentencia **posterior** al inicio de
W (§12.2):

| Lo que lee T-V13-2 | ¿Puede ser falso? | Decisión | ¿Es correcta? |
|---|---|---|---|
| `active` **confirmado** | No: por el lema 1 no puede volver a `provisioned`; por el lema 2 y H5 no se borra ni se recrea mientras W está en curso | **Permite** | Sí: el estado final no viola V13 |
| `provisioned` **confirmado** | Puede estar ya activado por una transacción sin confirmar | **Rechaza** | Sí: si B7 llega a confirmarse, es un rechazo **conservador** (la operación se puede repetir); si no, el rechazo era necesario |
| `active` escrito por la **propia** transacción (B7 actualiza el perfil antes que S, §12.1) | No: es la escritura propia, visible para las sentencias siguientes | **Permite** | Sí: el perfil se confirma `active` junto con la membresía; si la transacción se deshace, se deshacen las dos |
| Perfil insertado por **otra** transacción **sin confirmar** | No es visible | **Rechaza** (`v13_profile_unknown`) | Conservador. T-V13-2 se ejecuta antes que la comprobación de la clave foránea, así que no espera |
| Perfil **inexistente** | — | **Rechaza** (`v13_profile_unknown`), es decir, falla cerrado | Sí. La clave foránea también lo rechazaría, pero la regla no depende de ella |
| **No se puede leer** (falta SELECT, RLS futuro que oculta la fila) | — | La SELECT devuelve error (42501) o ninguna fila → **rechaza** | Sí: falla cerrado; ninguna escritura prohibida pasa |
| Perfil **borrado** en concurrencia | El rol de operaciones no puede borrarlo (lema 2). Para `pocg_fixture`: si lo borra antes de la lectura, T-V13-2 no lo encuentra y rechaza; si lo borra después y **no** lo recrea, la comprobación de la clave foránea de W falla con 23503 | Rechaza | Correcto. **No demostrado con una prueba** |
| Perfil **borrado y recreado `provisioned`** con el mismo id, entre la lectura de T-V13-2 (que vio `active`) y la comprobación de la clave foránea de W | **Sí puede ser falso**: la lectura vio `active`, pero en el commit de W el perfil es otro, `provisioned`. Si la comprobación de la clave foránea encuentra la fila nueva, W confirmaría una violación | **Permitiría** | **Hueco real**, detectado en la revisión 7. Queda **excluido por H5** (nadie borra ni recrea perfiles con operaciones en curso). **[Doc PG / Pendiente]** No se ha comprobado si la clave foránea, en READ COMMITTED, ve la fila recreada; no se afirma ni lo uno ni lo otro. Si en el futuro se necesitara sin H5, haría falta prohibir DELETE de perfiles a todos los roles salvo el reinicio completo |

**Cubre escrituras sobre membresías existentes** (UPDATE), no solo INSERT:

- T-V13-2 actúa en BEFORE INSERT **y** BEFORE UPDATE de fila.
- Evalúa la fila `NEW` completa, así que cubre:
  - los cambios de estado (`pending` → `active`/`suspended`/`removed` sin anonimizar);
  - las reactivaciones (`removed`/`suspended` → `active`);
  - los cambios de `user_id` hacia un perfil `provisioned`;
  - los cambios de `anonymized_at` a nulo.

**Teorema (preservación).** Bajo H1–H5, sea T una transacción que confirma, con σ₀ el estado confirmado justo antes de su
commit y σ₁ el estado justo después. Entonces **Viol(σ₁) ⊆ Viol(σ₀)**: T **no introduce** ningún par nuevo, tenga o no
`pocg.guard` activo.

**Corolario (la forma que pediste).** Si V13 se cumple al comienzo (Viol = ∅) y todas las transacciones confirmadas cumplen
H1–H5, V13 se cumple después de cada commit. **El corolario necesita V13-INI** (DR7-1) para establecer el «Viol = ∅» inicial.

**Demostración.** Sea (P, M) ∈ Viol(σ₁). Se distinguen casos según lo que T escribió:

- **(a) T escribió M** (INSERT o UPDATE; su última escritura deja M viva, no `pending` y con `user_id = P`). T-V13-2 se ejecutó
  sobre esa escritura y leyó P (lema 3): si leyó un valor distinto de `active`, rechazó y T no confirma. Si leyó `active`
  confirmado, por el lema 1 y H5 P sigue `active` en σ₁, contradicción. Si leyó su propio `active` (B7), P solo podría volver a
  `provisioned` con un UPDATE que T-V13-1 rechaza, contradicción. Esto incluye cambiar `user_id` hacia P y quitar la
  anonimización (`anonymized_at` a nulo), porque los dos son UPDATE con `NEW` vivo.
- **(b) T no escribió M, pero cambió P de `active` a `provisioned`.** T-V13-1 lo rechaza (lema 1).
- **(c) T no escribió M y creó P.** Imposible: M ya existía en σ₀ y referencia a P, así que P existía antes (clave foránea, **no**
  G-V13a). La recreación de P la excluyen el lema 2, H3 y H5.
- **(d) T no escribió ni M ni P.** Entonces M y P son iguales en σ₀ y en σ₁, así que (P, M) ∈ Viol(σ₀).

En los casos (a)–(c) T no confirma; en el (d) el par ya existía. Ningún caso usa R2 ni la guardia. ∎

**El caso (d) es exactamente el contraejemplo:** la corrupción preexistente **persiste**. El teorema no la elimina y no lo
pretende.

**Consecuencias que se usan en el resto del documento:**

- Una escritura de `pocg_app` sobre una fila **ya corrupta** que la deje en el conjunto prohibido (por ejemplo, cambiar solo
  `anonymize_deferred_reason`) **falla** con 23514. Los disparadores no reparan, pero tampoco dejan reescribir la fila corrupta
  sin sacarla del conjunto prohibido.
- La prevención es una propiedad **de cada commit**; la ausencia de violaciones en un instante dado necesita además la detección
  (V13-INI y la auditoría posterior).

**Dependencia del aislamiento.** La demostración vale en READ COMMITTED y en REPEATABLE READ. En REPEATABLE READ, T-V13-2 puede
leer una instantánea anterior. Por el lema 1, esa instantánea solo puede mostrar `provisioned` cuando el perfil ya es `active`
(rechazo conservador), o no mostrar un perfil recién creado (rechazo). Nunca muestra un `active` que ya no lo sea. **La
linealizabilidad de las operaciones sí depende de READ COMMITTED** (§12.4). La relación entre la instantánea de la sentencia
que dispara y la lectura dinámica de T-V13-2 está en §12.2 («Volatilidad e instantáneas»); **no está probada empíricamente**.

**Lo que la demostración no cubre:**

- **la corrupción preexistente** (caso d): ni la elimina ni la detecta;
- el estado anterior a la instalación de T-V13-1/2;
- y, fuera del modelo de amenaza (§12.3): superusuario, propietario de las tablas o de las funciones, cualquier miembro de
  `pocg_owner`, `session_replication_role = replica` (`pocg_inject` o `pocg_fixture` según DR6-3/DR6-3b), DDL, y un rol con
  BYPASSRLS **si** en el futuro T-V13-2 pasa a depender de RLS.

#### 6.2.3 Comprobación global de B7 (DR5-3, alcance corregido)

| Aspecto | Especificación |
|---|---|
| Función | **Detectar corrupción previa del perfil P de esta B7**: filas prohibidas de P ya confirmadas, escritas por un rol privilegiado (inyección con `replica`, el propietario o el superusuario) o antes de instalar T-V13-2. **No protege frente a escrituras concurrentes**: de eso se encarga T-V13-2, y R2 + G-V13c coordinan las operaciones con guardia |
| Lo que **no** hace | No mira otros perfiles. **No repara:** responde `INTERNAL` sin escrituras, así que la fila corrupta **permanece** y la auditoría V13 la sigue señalando. No sustituye a V13-INI ni a la auditoría posterior (§16) |
| Por qué hace falta aunque exista T-V13-2 | Si los datos ya estaban corruptos, B7 **ocultaría** la violación al activar P (después de B7, V13 se cumpliría) |
| Consulta | `SELECT 1 FROM memberships WHERE user_id = :P AND anonymized_at IS NULL AND status <> 'pending' AND id <> :S LIMIT 1` |
| Alcance | **Todas** las organizaciones y **todos** los roles. **Incluye** `active`, `suspended` y `removed` sin anonimizar. Excluye solo S, que el paso 4 trata (B7-20 incluye `removed` sin anonimizar) |
| Índice | Parcial de prueba `memberships (user_id) WHERE anonymized_at IS NULL` (categoría D-5). Como el WHERE de la consulta incluye `anonymized_at IS NULL`, el planificador **puede** usarlo. **No se afirma** que lo use ni que la consulta esté optimizada: depende de las estadísticas, y con tablas pequeñas es probable un recorrido secuencial |
| Bloqueos | Ninguno nuevo |
| Resultado | `INTERNAL` (`details.reason = integrity_v13`), sin escrituras |
| Concurrencia (con T-V13-2) | Un escritor concurrente del rol de operaciones, con o sin guardia, no puede confirmar una fila prohibida **nueva** de P mientras P esté `provisioned` (teorema de preservación, caso a). La consulta no ve filas sin confirmar, pero no hace falta. Ver el intercalado de R-B7-UNGUARDED (§22.1) |

**Orden de B7** (ascendente, coincide con §12.1):

1. Descubrimiento de la organización de S, sin bloqueo (columna inmutable).
2. R1 C de la organización.
3. **R2 X de P.**
4. R3 X S.
5. R4 C K.
6. R6 X I.
7. R7 X (K, S) si existe.
8. HOLD.
9. Pasos 1–4 de §6.1.
10. **Comprobación global** (paso 5).
11. V14 (paso 6).
12. Escrituras en este orden: **P → S → I → inscripción** (P primero; T-V13-2 de S lee P `active`, escrito por la propia
    transacción).
13. Comprobaciones previas al commit (§16) → COMMIT.

**Pruebas de esta sección:**

| Prueba | Alcance | Estado inicial | Operación | Esperado | Mutación que debe detectarse |
|---|---|---|---|---|---|
| `I-B7-V13-global` | **Solo corrupción previa**; **secuencial**, no cuenta como concurrente | P `provisioned`, S1 `pending` con invitación, S2 `active` (variante B: `suspended`; variante C: `removed` sin anonimizar) en O2. S2 se inyecta con `inject_corruption` (`pocg_inject` con DR6-3b; `pocg_fixture` + `replica` con DR6-3, §12.3.3). Después de B7, V13-AUDIT sigue devolviendo S2: B7 **detecta pero no repara** | B7 sobre S1 (`pocg_app`, con guardia) | `INTERNAL` (`integrity_v13`), sin escrituras (categoría E) | **MUT-B7-NOGLOBAL** (B7 omite el paso 5). B7 escribe P → `active` y S1 → `active`; T-V13-2 lo permite porque ve su propio P `active`; resultado `OK`. Se detecta por el resultado y por la categoría (E con escrituras) |
| **R-B7-UNGUARDED** | **Concurrente** | §22.1 | — | — | MUT-V13-PERM-OFF |
| **R-C8-B7 + MUT-V13-C8P** | **Concurrente** | §22.1 | — | — | MUT-V13-C8P, en cuatro configuraciones |

### 6.3 Matriz exhaustiva

Las filas B7-1 a B7-22 son las de la revisión 4, con el resultado de la fila B7-20 precisado. Se añaden B7-17b, B7-23 y B7-24.

| # | Perfil P | Membresía S | Otra membresía del usuario | Inscripción (K, S) | Invitación I | Organización / clase | Resultado (motivo) | Cat. | Escrituras | Estado final (P / S / inscripción / I) |
|---|---|---|---|---|---|---|---|---|---|---|
| B7-1 | provisioned | pending | — | ninguna | pending, vigente | activa / activa | `OK` | T | `profiles` U, `memberships` U, `class_enrollments` I, `invitations` U | active / active / active / accepted |
| B7-2 | provisioned | pending | — | pending | ídem | ídem | `PROMOTED` | T | Ídem, con `class_enrollments` U | active / active / active / accepted |
| B7-3 | provisioned | pending | — | removed | ídem | ídem | `REACTIVATED` (D6) | T | Ídem | active / active / active / accepted |
| B7-4 | provisioned | pending | Otra **`pending`** (profesor, u otra organización) | ninguna | ídem | ídem | `OK`; la otra no se toca | T | Como B7-1 | La otra sigue `pending` (perfil `active`: V13 se cumple) |
| B7-5 | provisioned | pending | — | ninguna | ídem | activa / **archivada** | `OK` (D5-d) | T | Como B7-1 | active / active / active (F1 → `ASSIGNMENT_UNAVAILABLE`) / accepted |
| B7-6 | provisioned | pending | — | — | no existe | — | `INVITATION_INVALID` (`missing`) | E | — | Sin cambios |
| B7-7 | provisioned | pending | — | — | De una clase de otra organización | — | `INVITATION_INVALID` (`mismatch`) | E | — | Sin cambios |
| B7-8 | provisioned | pending | — | — | pending, **vencida** | — | `INVITATION_INVALID` (`expired`) | E | — | Sin cambios |
| B7-9 | provisioned | pending | — | — | **revoked** | — | `INVITATION_INVALID` (`revoked`) | E | — | Sin cambios |
| B7-10 | active | active | — | active | **accepted** (reintento tras el éxito) | — | `INVITATION_INVALID` (`consumed`) | E | — | Sin cambios |
| B7-11 | provisioned | pending | — | ninguna | pending, vigente | **organización suspendida** / activa | `ORG_UNAVAILABLE` | E | — | Sin cambios |
| B7-12 | provisioned | pending | — | ninguna | pending, vigente | suspendida / archivada | `ORG_UNAVAILABLE` | E | — | Sin cambios |
| B7-13 | provisioned | pending | — | ninguna | pending, **vencida** | activa / archivada | `INVITATION_INVALID` (`expired`) | E | — | Sin cambios |
| B7-14 | provisioned | pending | — | — | De otra clase u otra membresía | — | `INVITATION_INVALID` (`mismatch`) | E | — | Sin cambios |
| B7-15 | P ≠ usuario de S | — | — | — | — | — | `INVITATION_INVALID` (`mismatch`) | E | — | Sin cambios |
| B7-16 | active | pending | — | — | pending, vigente | — | `INVITATION_INVALID` (`not_pending_activation`) | E | — | Sin cambios |
| B7-17 | **active** | removed (anonimizada o no) | — | — | pending | — | `INVITATION_INVALID` (`not_pending_activation`) | E | — | Sin cambios |
| B7-17b | provisioned | removed **anonimizada** (fuera de V13) | — | — | pending | — | `INVITATION_INVALID` (`not_pending_activation`) | E | — | Sin cambios |
| B7-18 | **active** | suspended | — | — | pending | — | `INVITATION_INVALID` (`not_pending_activation`) | E | — | Sin cambios |
| B7-19 | provisioned | La de la invitación es de otro rol | — | — | pending | — | `INVITATION_INVALID` (`mismatch`) | E | — | Sin cambios |
| B7-20 | provisioned | **active**, **suspended** o **removed sin anonimizar** (viola V13 en S) | — | — | pending | — | `INTERNAL` (`integrity_v13`) | E | — | Sin cambios |
| B7-21 | provisioned | pending | — | **active** (viola V14) | pending | — | `INTERNAL` (`integrity_v14`) | E | — | Sin cambios |
| B7-22 | — | — | — | — | — | — | Reintento tras un B7 **no confirmado**: como B7-1 a B7-3 | T | — | — |
| **B7-23** | provisioned | pending | **Otra `active`** (viola V13, datos sin guardia) | ninguna | pending, vigente | activa / activa | `INTERNAL` (`integrity_v13`) | E | — | Sin cambios; V13 lo detecta |
| **B7-24** | provisioned | pending | **Otra `suspended`** (viola V13, datos sin guardia) | ninguna | ídem | ídem | `INTERNAL` (`integrity_v13`) | E | — | Sin cambios |

**Notas:**

- B7-17 y B7-18 especifican ahora el perfil `active`. Con el perfil `provisioned`, una S `suspended` o `removed` sin
  anonimizar es B7-20, y una S anonimizada es B7-17b.
- B7 no tiene categoría I, y su reintento tras el éxito es E.
- Δcap = 0 en todas las filas.

## 7. C6

### 7.1 Contrato funcional por modo

**Texto del maestro (C6):**

- `invite_only`: el actor debe tener ya una membresía de estudiante activa; si no, `CODE_INVALID`.
- `code_with_approval`: crea o reactiva la membresía de estudiante en `pending` y una inscripción `pending`.
- `code_auto` (solo organizaciones individuales): membresía e inscripción `active`, comprobando `max_students`.
- Un estudiante retirado que vuelve a canjear queda en `pending` aunque sea `code_auto`.
- Ya inscrito y activo: éxito idempotente sin gastar un uso.

**Decisiones aprobadas que acotan el contrato:**

- D1 (v0.3.7): inscripción `removed` → `pending`, con gasto de uso.
- X3: membresía retirada con `code_auto` → membresía y inscripción `pending`.
- La activación de una membresía `pending` corresponde **solo** a B7 (activación de la cuenta) o a C8 (aprobación). M1 nunca
  activa (revisión 3, §9.1).
- D5-c sobre los códigos agotados.

**Lo que significa cada estado `pending` previo.** Con un perfil `active` (C6 lo exige), una membresía o inscripción `pending`
solo puede venir de:

1. un canje anterior con `code_with_approval`;
2. un reingreso (D1 o X3), incluso con `code_auto`;
3. una aprobación pendiente creada antes de que la organización cambiara de modo.

**En los tres casos es una solicitud que espera la aprobación del profesor (C8).**

**Pregunta 3: ¿`code_auto` deja `pending`, promueve a `active` o conserva lo existente?**

- **Membresía existente `pending` → se conserva `pending`; nunca se promueve.**
  - Promoverla con un código saltaría la aprobación que exige X3 (reingreso) o que quedó pendiente con el modo anterior.
  - Y daría a C6 una vía de activación que el contrato reserva a B7 y C8.
- **Inscripción existente `pending` → se conserva** (`ALREADY_PENDING`), por el mismo motivo.
- **Con la membresía `pending`, una inscripción nueva o reactivada nace `pending`**, nunca `active`. V14 prohíbe la inscripción
  `active` con la membresía `pending`, y la solicitud sigue esperando aprobación.
- **Membresía `active` + sin inscripción → inscripción `active`**: es el caso «inscripción `active`» del maestro.
- **Membresía `active` + inscripción `removed` → `pending`**: D1, «un estudiante retirado que vuelve a canjear queda en
  `pending`».
- **Sin membresía → membresía e inscripción `active`** (maestro).
- **Membresía `removed` → ambas `pending`** (X3).

**`code_with_approval`:**

- Lo que se crea o reactiva queda `pending`.
- Una membresía `active` no se degrada.
- Lo que ya está `pending` se conserva.

**`invite_only`:**

- Solo con la membresía `active`.
- La inscripción nace o se reactiva **`pending`** (O-20, contrato de CON-37b).

**Comparación de los modos** (solo filas de éxito; sin superposiciones):

| Membresía previa → | ninguna | `removed` | `pending` | `active` | `suspended` |
|---|---|---|---|---|---|
| `invite_only` | rechazo | rechazo | rechazo | inscripción → **pending** | rechazo |
| `code_with_approval` | m **pending** + e **pending** | m → **pending** + e **pending** | m **pending** (se conserva) + e **pending** | m **active** + e **pending** | rechazo |
| `code_auto` | m **active** + e **active** | m → **pending** + e **pending** (X3) | m **pending** (se conserva) + e **pending** | m **active** + e: ninguna → **active**; removed → **pending** (D1) | rechazo |

### 7.2 Orden de evaluación

Se evalúa después de HOLD, con t el instante efectivo.

1. **Autenticidad y vigencia del código, clase y organización:** el código existe, `active`, `expires_at > t`; la clase está
   `active`; la organización está `active`. Si no → `CODE_INVALID`.
2. **Actor:** perfil `active`. Si no → `CODE_INVALID`.
3. **Autorización por modo:** `invite_only` exige la membresía `active`; los modos con código rechazan `suspended`. Si no →
   `CODE_INVALID`.
4. **Coherencia V14** de la pareja (membresía, inscripción). Si no → `INTERNAL`.
5. **Idempotencia** (ninguna entidad cambia): `ALREADY_ENROLLED` / `ALREADY_PENDING`.
6. **Disponibilidad de usos:** `max_uses` nulo → disponible; si no, `use_count < max_uses`. Si no → `CODE_INVALID`.
7. **Capacidad,** si la membresía entra en el conjunto contado. Si no hay plaza → `ENTITLEMENT_LIMIT`; con límite nulo →
   `INTERNAL`.
8. **Escritura.**

**Garantías del orden para la idempotencia (revisión 7, aclaración; sin cambio de comportamiento):**

| Garantía | Por qué se cumple |
|---|---|
| Autenticidad, vigencia, revocación, clase, organización, perfil, autorización por modo y V14 se validan **antes** de la idempotencia | Son los pasos 1–4; la idempotencia es el paso 5. El orden es estricto: un paso posterior no se evalúa si uno anterior rechaza |
| Un código **revocado** o **vencido** no aprovecha el resultado idempotente | Revocado y vencido se rechazan en el paso 1 (G2, G3) **aunque** el actor ya esté inscrito o tenga la solicitud pendiente. Pruebas: G2, G3, `I-C6-retry-revoked`, `I-C6-retry-expired` y sus variantes `pending` (§7.3.6) |
| Un segundo intento **no consume usos ni capacidad** | Las filas I no escriben (categoría I: ninguna escritura) y el paso 5 precede a los pasos 6 (usos) y 7 (capacidad), que **no se evalúan**. Lo comprueban §16 (escrituras por tabla, Δuso = 0, Δcap = 0), N4 y `I-C6-retry-lastuse` / `-capfull` |
| El código **agotado** no impide la idempotencia | El agotamiento se evalúa en el paso 6, después del 5 |

**Compatibilidad de `ALREADY_PENDING` con el código agotado y D5-c (I3, A6, U6, U9).**

- **Qué dice D5-c (aprobada):** «código agotado + ya inscrito → `ALREADY_ENROLLED`, sin uso, después de validar autenticidad,
  vigencia, revocación, pertenencia y autorización».
- **Qué no dice:** D5-c **no** menciona la solicitud pendiente. Las filas I3, A6, U6 y U9 (agotado → `ALREADY_PENDING`) **no
  están cubiertas literalmente** por D5-c.
- **Por qué son compatibles:** aplican la **misma regla** que D5-c a la otra situación en la que el canje no cambiaría nada:
  - las mismas validaciones previas (pasos 1–4);
  - ninguna escritura, ni uso, ni capacidad;
  - el estado devuelto es el persistido.
  Responder `CODE_INVALID` a quien ya tiene su solicitud registrada sería incoherente con responder `ALREADY_ENROLLED` a quien ya
  está inscrito con el mismo código agotado. D5-c no se contradice: su caso (I4, A10, U10) sigue dando `ALREADY_ENROLLED`.
- **Estado:** es una **extensión** de D5-c, presente en la matriz desde la revisión 4. No es una decisión aprobada por separado.
  Forma parte de DR5-1, **pendiente**. Alternativa (DR5-1b, §20): agotado + solicitud pendiente → `CODE_INVALID`. Solo cambiaría
  la columna «Condición» de I3, A6, U6 y U9; **no** afecta a `code_auto`, D1 ni X3.

### 7.3 Matriz exhaustiva

**Condiciones por defecto en todas las filas, salvo que digan otra cosa:**

- código válido, vigente y con `max_uses = NULL`;
- clase y organización activas;
- perfil `active`.

**Notación:**

- «Membresía» = membresía de **estudiante**, sin anonimizar, del actor en la organización; «ninguna» incluye «solo anonimizadas».
- Escrituras: **m** = `memberships`, **e** = `class_enrollments`, **d** = `class_join_codes`.
- Δuso y Δcap: cambio de `use_count` y del recuento.
- **Cada combinación (modo, membresía, inscripción, condición) aparece en una sola fila.**

#### 7.3.1 Rechazos previos (paso 1–2, en todos los modos y para cualquier membresía o inscripción)

| # | Condición | Resultado | Cat. | Escrituras | Estado final | Δuso | Δcap |
|---|---|---|---|---|---|---|---|
| G1 | Código inexistente | `CODE_INVALID` | E | — | Sin cambios | 0 | 0 |
| G2 | Código **revocado** (incluso si el actor ya está inscrito) | `CODE_INVALID` | E | — | Sin cambios | 0 | 0 |
| G3 | Código **vencido** (`expires_at <= t`; incluso si ya está inscrito) | `CODE_INVALID` | E | — | Sin cambios | 0 | 0 |
| G4 | Clase archivada | `CODE_INVALID` | E | — | Sin cambios | 0 | 0 |
| G5 | Organización suspendida | `CODE_INVALID` | E | — | Sin cambios | 0 | 0 |
| G6 | Perfil `provisioned` | `CODE_INVALID` | E | — | Sin cambios | 0 | 0 |

#### 7.3.2 `invite_only`

| # | Membresía | Inscripción | Condición | Resultado | Cat. | Escrituras | m final | e final | Δuso | Δcap |
|---|---|---|---|---|---|---|---|---|---|---|
| I1 | active | ninguna | — | `OK` | T | e I, d U | active | pending | +1 | 0 |
| I2 | active | removed | — | `REACTIVATED_PENDING` | T | e U, d U | active | pending | +1 | 0 |
| I3 | active | pending | agotado o no | `ALREADY_PENDING` | I | — | active | pending | 0 | 0 |
| I4 | active | active | agotado o no (D5-c) | `ALREADY_ENROLLED` | I | — | active | active | 0 | 0 |
| I5 | active | ninguna o removed | **agotado** | `CODE_INVALID` | E | — | active | sin cambios | 0 | 0 |
| I6 | ninguna, pending, suspended o removed (código de otra organización, sin autorización) | cualquiera | — | `CODE_INVALID` | E | — | sin cambios | sin cambios | 0 | 0 |

#### 7.3.3 `code_with_approval`

| # | Membresía | Inscripción | Condición | Resultado | Cat. | Escrituras | m final | e final | Δuso | Δcap |
|---|---|---|---|---|---|---|---|---|---|---|
| A1 | ninguna | ninguna | — | `OK` | T | m I, e I, d U | **pending** (nueva) | pending | +1 | +1 |
| A2 | removed | ninguna | — | `OK` | T | m U, e I, d U | **pending** (reactivada) | pending | +1 | +1 |
| A3 | removed | removed | — | `REACTIVATED_PENDING` | T | m U, e U, d U | **pending** | pending | +1 | +1 |
| A4 | pending | ninguna | — | `OK` | T | e I, d U | pending (se conserva) | pending | +1 | 0 |
| A5 | pending | removed | — | `REACTIVATED_PENDING` | T | e U, d U | pending | pending | +1 | 0 |
| A6 | pending | pending | agotado o no | `ALREADY_PENDING` | I | — | pending | pending | 0 | 0 |
| A7 | active | ninguna | — | `OK` | T | e I, d U | active | pending | +1 | 0 |
| A8 | active | removed | — | `REACTIVATED_PENDING` | T | e U, d U | active | pending | +1 | 0 |
| A9 | active | pending | agotado o no | `ALREADY_PENDING` | I | — | active | pending | 0 | 0 |
| A10 | active | active | agotado o no | `ALREADY_ENROLLED` | I | — | active | active | 0 | 0 |
| A11 | suspended | cualquiera | — | `CODE_INVALID` | E | — | suspended | sin cambios | 0 | 0 |
| A12 | pending | **active** (viola V14) | — | `INTERNAL` | E | — | — | — | 0 | 0 |
| A13 | removed | **pending** o **active** (viola V14) | — | `INTERNAL` | E | — | — | — | 0 | 0 |
| A14 | Filas A1–A5, A7, A8 | — | **agotado** | `CODE_INVALID` | E | — | sin cambios | sin cambios | 0 | 0 |
| A15 | Filas A1–A3 | — | con usos; **recuento = límite** | `ENTITLEMENT_LIMIT` | E | — | sin cambios | sin cambios | 0 | 0 |
| A16 | Filas A1–A3 | — | con usos; **límite nulo** | `INTERNAL` (`entitlement_not_configured`) | E | — | sin cambios | sin cambios | 0 | 0 |

#### 7.3.4 `code_auto`

| # | Membresía | Inscripción | Condición | Resultado | Cat. | Escrituras | m final | e final | Δuso | Δcap |
|---|---|---|---|---|---|---|---|---|---|---|
| U1 | ninguna | ninguna | — | `OK` | T | m I, e I, d U | **active** (nueva) | **active** | +1 | +1 |
| U2 | removed | ninguna | — | `OK` (X3) | T | m U, e I, d U | **pending** | pending | +1 | +1 |
| U3 | removed | removed | — | `REACTIVATED_PENDING` (X3) | T | m U, e U, d U | **pending** | pending | +1 | +1 |
| U4 | pending | ninguna | — | `OK` | T | e I, d U | pending (**se conserva, no se promueve**) | **pending** (V14) | +1 | 0 |
| U5 | pending | removed | — | `REACTIVATED_PENDING` | T | e U, d U | pending | pending | +1 | 0 |
| U6 | pending | pending | agotado o no | `ALREADY_PENDING` (**no se promueve**) | I | — | pending | pending | 0 | 0 |
| U7 | active | ninguna | — | `OK` | T | e I, d U | active | **active** | +1 | 0 |
| U8 | active | removed | — | `REACTIVATED_PENDING` (D1) | T | e U, d U | active | **pending** | +1 | 0 |
| U9 | active | pending | agotado o no | `ALREADY_PENDING` (**no se promueve**) | I | — | active | pending | 0 | 0 |
| U10 | active | active | agotado o no | `ALREADY_ENROLLED` | I | — | active | active | 0 | 0 |
| U11 | suspended | cualquiera | — | `CODE_INVALID` | E | — | suspended | sin cambios | 0 | 0 |
| U12 | pending | **active** (viola V14) | — | `INTERNAL` | E | — | — | — | 0 | 0 |
| U13 | removed | **pending** o **active** (viola V14) | — | `INTERNAL` | E | — | — | — | 0 | 0 |
| U14 | Filas U1–U5, U7, U8 | — | **agotado** | `CODE_INVALID` | E | — | sin cambios | sin cambios | 0 | 0 |
| U15 | Filas U1–U3 | — | con usos; **recuento = límite** | `ENTITLEMENT_LIMIT` | E | — | sin cambios | sin cambios | 0 | 0 |
| U16 | Filas U1–U3 | — | con usos; **límite nulo** | `INTERNAL` | E | — | sin cambios | sin cambios | 0 | 0 |

#### 7.3.5 Variantes de `max_uses` y de la capacidad (en cualquier modo)

| # | Condición | Se aplica a | Resultado |
|---|---|---|---|
| N1 | `max_uses = NULL` con `use_count` alto (10⁶) | Cualquier fila T (pruebas: I1, A1, U1, U7) | El de la fila: **ilimitado**; `use_count` + 1 |
| N2 | `max_uses = N`, `use_count = N − 1` | Cualquier fila T (pruebas: I1, A1, U1) | El de la fila; `use_count = N` |
| N3 (**alias, no cuenta**) | `max_uses = N`, `use_count = N` | — | Es la condición «agotado» de **I5, A14 y U14**; no es una fila nueva ni añade cobertura |
| N4 | Recuento = límite o límite nulo | Filas idempotentes (I3, I4, A6, A9, A10, U6, U9, U10) y filas T sin Δcap (I1, I2, A4, A5, A7, A8, U4, U5, U7, U8) | El de la fila: el límite **no se consulta** |

**Recuento:** 44 filas (G1–G6, I1–I6, A1–A16, U1–U16) más **3 variantes** (N1, N2, N4). N3 es un alias y no cuenta.

**Respuesta (H-1):** en toda fila T o I, `membership_status` y `enrollment_status` son obligatorios y son los de las columnas
«m final» y «e final»; en las T, además `membership_change ∈ {created, reactivated, unchanged}`. Por ejemplo, A2 y U2 dan `OK`
con `membership_status = pending`, `enrollment_status = pending` y `membership_change = reactivated`. Los campos **no son una
autorización** (§2).

**Correspondencia con la revisión 4:**

| Revisión 4 | Revisión 5 |
|---|---|
| C6-1 | I4, A10, U10 |
| C6-2 | Ídem, con agotado |
| C6-3, C6-4, C6-5, C6-7, C6-8 | G2, G3, G1, G4/G5, G6 |
| C6-6 | I6 |
| C6-9 a C6-13 | I1, I2, I3, I5, I6 |
| C6-14 | A1 |
| C6-15 | A2/A3 |
| C6-16 | A9/U9 |
| **C6-17** | **A7/A8**; ya no incluye `code_auto` |
| **C6-18** | **A6/U6** |
| **C6-19** | **A4/A5 y U4/U5**, separadas por modo |
| C6-20 | A11/U11 |
| C6-21 a C6-25 | U1, U7, U8, U10, U2/U3 |
| C6-26 a C6-28 | A15/U15, A16/U16, A14/U14 |
| C6-29 | N4 |
| C6-30, C6-31 | A12/U12, A13/U13 |
| C6-32 a C6-34 | N1, N2, N3 (C6-34 **se conserva**; N3 es un alias de I5/A14/U14 y no cuenta en el recuento de filas) |

Ninguna fila desaparece sin sustituto.

#### 7.3.6 Reintentos de C6 (H-3; pruebas futuras propuestas, no ejecutadas)

**Qué es un reintento:** el **mismo actor** canjea el **mismo código** después de un primer canje **confirmado**, sin otra
operación entre medias y en el mismo modo. Un reintento tras un primer intento **no confirmado** no es un reintento: el estado no
cambió y se aplica la fila de partida otra vez.

En todos los casos, el segundo intento, respecto al estado después del primero:

- es categoría **I**;
- no escribe nada;
- tiene Δuso = 0 y Δcap = 0;
- devuelve en `membership_status` y `enrollment_status` el estado persistido.

| Prueba | Modo | Estado inicial | Primer canje (T) | Estado tras el primero | Segundo canje | Esperado del segundo | ¿Es un reintento idempotente? |
|---|---|---|---|---|---|---|---|
| `I-C6-retry-I1` | `invite_only` | m `active`, sin inscripción, código con usos | I1 `OK` (+1 uso) | m `active`, e `pending` | Mismo actor y código | I3 `ALREADY_PENDING`: (`active`, `pending`) | Sí |
| `I-C6-retry-A1` | `code_with_approval` | Sin membresía | A1 `OK` (+1 uso, +1 cap) | m `pending` (nueva), e `pending` | Ídem | A6 `ALREADY_PENDING`: (`pending`, `pending`) | Sí |
| `I-C6-retry-A2` | `code_with_approval` | m `removed`, sin inscripción | A2 `OK` (+1, +1) | m `pending` (reactivada), e `pending` | Ídem | A6: (`pending`, `pending`) | Sí |
| `I-C6-retry-A7` | `code_with_approval` | m `active`, sin inscripción | A7 `OK` (+1) | m `active`, e `pending` | Ídem | A9 `ALREADY_PENDING`: (`active`, `pending`) | Sí |
| `I-C6-retry-U1` | `code_auto` | Sin membresía | U1 `OK` (+1, +1) | m `active`, e `active` | Ídem | U10 `ALREADY_ENROLLED`: (`active`, `active`) | Sí |
| `I-C6-retry-U2` | `code_auto` | m `removed`, sin inscripción | U2 `OK` (+1, +1) | m `pending`, e `pending` | Ídem | U6 `ALREADY_PENDING`: (`pending`, `pending`) | Sí |
| `I-C6-retry-U4` | `code_auto` | m `pending`, sin inscripción | U4 `OK` (+1) | m `pending`, e `pending` | Ídem | U6: (`pending`, `pending`) | Sí |
| `I-C6-retry-U7` | `code_auto` | m `active`, sin inscripción | U7 `OK` (+1) | m `active`, e `active` | Ídem | U10: (`active`, `active`) | Sí |
| `I-C6-retry-U8` | `code_auto` | m `active`, e `removed` | U8 `REACTIVATED_PENDING` (+1) | m `active`, e `pending` | Ídem | U9 `ALREADY_PENDING`: (`active`, `pending`) | Sí |

**Parejas adicionales:** son las demás filas T, con el mismo razonamiento; no las pediste, pero completan la cobertura.

| Prueba | Pareja |
|---|---|
| `I-C6-retry-I2` | I2 → I3 |
| `I-C6-retry-A3` | A3 → A6 |
| `I-C6-retry-A4` | A4 → A6 |
| `I-C6-retry-A5` | A5 → A6 |
| `I-C6-retry-A8` | A8 → A9 |
| `I-C6-retry-U3` | U3 → U6 |
| `I-C6-retry-U5` | U5 → U6 |

**Variantes que también se comprueban:**

| Prueba | Situación | Esperado del segundo |
|---|---|---|
| `I-C6-retry-lastuse` | Variante de A1 y U1 con `max_uses = 1`: el primer canje gasta el último uso | Sigue siendo I (D5-c), sin uso, `use_count = 1` |
| `I-C6-retry-capfull` | Variante de A1 y U1 en la que el primer canje ocupa la **última plaza** | Sigue siendo I: no consulta el límite (D5-a, N4) |
| `I-C6-retry-revoked` | Tras U1, el código se **revoca** (REVOKE_CODE) antes del segundo canje. **No es un reintento puro**: cambió el código | `CODE_INVALID` (G2), sin cambios. Confirma que la idempotencia no salta la revocación |
| **`I-C6-retry-expired`** (nueva, revisión 7) | Tras U1, el reloj de prueba avanza más allá de `expires_at` antes del segundo canje. **No es un reintento puro**: cambió el tiempo. [Código] El reloj existe: `pocg_clock()` lee `pocg.fixed_clock` (`schema.sql:90-91`) | `CODE_INVALID` (G3), sin escrituras, Δuso = 0, Δcap = 0, sin campos de estado (resultado E). Confirma que la idempotencia no salta el vencimiento |
| **`I-C6-retry-expired-pending`** (nueva) | Igual, tras A1 (solicitud `pending`) | `CODE_INVALID` (G3), **no** `ALREADY_PENDING` |
| **`I-C6-retry-revoked-pending`** (nueva) | Tras A1, REVOKE_CODE | `CODE_INVALID` (G2), **no** `ALREADY_PENDING` |
| **`I-C6-retry-lastuse-expired`** (nueva) | Variante de A1 con `max_uses = 1` (el primer canje agota el código) y después vencimiento | `CODE_INVALID` (G3): agotado **y** vencido no da `ALREADY_PENDING`; el vencimiento (paso 1) se evalúa antes que la idempotencia (paso 5) |

**¿Había ya una prueba equivalente al vencimiento?** Solo en parte. G3 («vencido, incluso si ya está inscrito») cubre el estado
final de U1, pero no demuestra el orden **tras un canje confirmado** ni el estado `pending`. Por eso se añaden las cuatro
variantes.

**Ninguna pareja deja de ser idempotente.** En todas, el estado después del primer canje coincide exactamente con la precondición
de la fila I indicada.

### 7.4 Lecturas de C6 y su protección

Sin cambios respecto a la revisión 4:

| Dato leído | Bloqueo que lo protege en C6 | Quién lo modifica | Bloqueo obligatorio de quien lo modifica | Prueba |
|---|---|---|---|---|
| `class_id` del código, `organization_id` de la clase | Ninguno (inmutables) | Nadie | Guardia de identidad | COV-guard |
| Estado, vigencia, `use_count` y `max_uses` del código | R6 X | C6, REVOKE_CODE | R6 X | T-USE-1 a T-USE-3, T-REV-C6 |
| Estado de la clase | R4 C | ARCHIVE, C3 | R4 X | T-ACT-C6 |
| Estado y modo de la organización | R1 C | ORG_UPDATE | R1 X | T-MODE-4, T-ORG-C6 |
| Estado del perfil | R2 C | B7 | R2 X | P-B7-C6 |
| Membresía viva (O, P, student) | Ranura X + R3 X | M1, B5, B7, C8, E8a | Ranura, R3 X | CON-37b, R-C6-C8, R-C6-M1, T-CAP-2 |
| Inscripción | R7 X | UNENROLL, C8, C7, B3, B7, E8a | R7 X; R3 + R4 | R-UN-C6, R-RE-C6B3 |
| Recuento | R1² X | B5, M1, C6; E8a (bajas) | R1² X para entrar | T-CAP-1 a T-CAP-5 |

**Estabilidad del modo:** C6 toma R1 C antes de leer el modo; toda escritura de `organizations` exige R1 X; R1 X es incompatible
con el R1 C retenido hasta el COMMIT. Lo prueban T-MODE-4 y MUT-MODE.

**Pruebas nuevas por el contrato por modo:**

- **R-C6-AUTO-C8:** con `code_auto`, C6 (U6: membresía y la inscripción `pending`) frente a C8, que aprueba la misma inscripción.
  - **A** (C8 primero): C8 `OK`; C6 relee `active`/`active` → `ALREADY_ENROLLED`.
  - **B** (C6 primero): C6 `ALREADY_PENDING`; C8 `OK`.
  - Lo serializa R3 X; carrera con coherencia del orden de *commit*.
  - En los dos órdenes se comprueban `membership_status` y `enrollment_status` frente a lo persistido.
- **MUT-C6-AUTO-PROMOTE:** `code_auto` promueve la membresía o la inscripción `pending` a `active`. Debe detectarse:
  - en U4 y U6 por resultado y postcondición;
  - en U6 además por la categoría (I con escrituras);
  - en U4 por V14 si la inscripción queda `active` con la membresía `pending`.
- **MUT-C6-APPROVAL-ACTIVE:** `code_with_approval` crea la inscripción `active`. Debe detectarse en A1 y A7 por la postcondición.

## 8. `max_uses`

**Semántica (DA-4, aprobada):**

- `max_uses IS NULL` = **ilimitado** (v0.2 «nulo», C5 «opcional»).
- `max_uses = N > 0`: como mucho N usos.
- `CHECK (max_uses IS NULL OR max_uses > 0)`.
- Comparación explícita en la operación: `disponible = (max_uses is None) or (use_count < max_uses)`.
- V12: `WHERE max_uses IS NOT NULL AND use_count > max_uses`.

**Consumo:** **exactamente un uso** si y solo si C6 **crea** la inscripción o la **reactiva** desde `removed`; cero en cualquier
otro caso. El cambio de membresía no añade ningún uso.

| Situación | Filas de §7.3 | Δuso |
|---|---|---|
| Creación de inscripción, sin cambio de membresía | I1, A4, A7, U4, U7 | +1 |
| Creación de inscripción con membresía nueva | A1, U1 | +1 |
| Creación de inscripción con membresía reactivada (reingreso) | A2, U2 | +1 (uno solo) |
| Reactivación de inscripción, sin cambio de membresía | I2, A5, A8, U5, U8 | +1 |
| Reactivación de inscripción con membresía reactivada (reingreso) | A3, U3 | +1 (uno solo) |
| Idempotente (agotado o no) | I3, I4, A6, A9, A10, U6, U9, U10 | 0 |
| Rechazo o integridad | G1–G6, I5, I6, A11–A16, U11–U16 | 0 |
| Variantes | N1, N2 (+1, como su fila base); N4 (como su fila base). N3 es un alias de I5/A14/U14 | — |

**Protección:** comparación e incremento después de HOLD, bajo R6 X, en la misma transacción. La guardia exige R6 X en cualquier
UPDATE de `class_join_codes`.

**Datos:**

| Ámbito | Configuración |
|---|---|
| Fixtures por defecto | `max_uses = NULL` |
| T-USE-1 y T-USE-2 | `max_uses = N`, `use_count = N − 1` |
| T-USE-3 | `max_uses = NULL` |
| Mezcla | 70 % NULL, 30 % con un límite entre 1 y 5 |

**Mutaciones:**

- **MUT-USE:** C6 sin R6, con guardia y sin guardia.
- **MUT-USE-NULL:** se detecta en N1.
- **MUT-USE-IDEM:** C6 gasta un uso en un resultado idempotente. Se detecta en I3, A6 y U6 por `use_count` y por la categoría
  (I con escrituras).
- **MUT-USE-DOUBLE:** C6 gasta dos usos en el reingreso. Se detecta en A3 y U3 por `use_count`.

## 9. Capacidad

- **Clave:** `capacidad(O) = pocg_akey(1, 2, O)`, entre R1 C y R2.
- **Recuento:** después de HOLD:
  `count(*) WHERE organization_id = O AND role = 'student' AND status IN ('active','pending') AND anonymized_at IS NULL`.

| Transición de membresía de estudiante | Ruta(s) | Δcap | Bloqueo | Guardia | Prueba |
|---|---|---|---|---|---|
| ∅ → pending | B5; C6 A1 | +1 | R1² X | INSERT contado sin R1² → PX001 | T-CAP-1, T-CAP-3, `I-CAP-B5` |
| ∅ → active | C6 U1; M1 (`target active`) | +1 | R1² X | Ídem | T-CAP-2, `I-CAP-auto` |
| removed → pending | C6 A2, A3, U2, U3; M1 | +1 | R1² X | UPDATE de no contado a contado sin R1² → PX001 | `I-CAP-react-pending` |
| removed → active | M1 | +1 | R1² X | Ídem; además T-V13-2 (permanente) y G-V13c (guardia): perfil `active` | `I-CAP-react-active` |
| suspended → active | M1 | +1 | R1² X | Ídem | `I-CAP-susp-active` |
| suspended → pending | Ninguna: M1 → `INVALID_STATE_TRANSITION` (DA-6) | — | — | — | `N-M1-susp-pending` |
| Anonimizada | Terminal; una membresía nueva cuenta +1 | +1 | R1² X | INSERT | `I-CAP-anon` |
| **pending → pending** (C6 A4, A5, U4, U5: se conserva) | C6 | 0 | R1² X (lo toma por el modo; no consulta el límite) | — | `I-CAP-c6-pending-full` (al límite → `OK`) |
| pending → active | B7, C8 | 0 | — | T-V13-2 (permanente) y G-V13c (guardia) | `I-CAP-B7`, `I-CAP-C8` |
| → removed + anonimizada | E8a | −1 | — | — | T-CAP-4 |

- **C6 sin aumento del recuento** (A4, A5, A7, A8, U4, U5, U7, U8): no consulta el límite, así que **nunca falla por capacidad**.
  Lo cubre N4.
- **V11 después de cada operación relevante:** antes y después de cada commit de B5, C6, M1, B7, C8 y E8a en `capscen`, `rscen`,
  `pscen`, `x38`, V-I y la mezcla.
- **Mutaciones:**
  - MUT-CAP-B5 y MUT-CAP-C6, con y sin guardia;
  - omisiones de R1² en COV;
  - **MUT-CAP-NOCOUNT-PENDING:** C6 consulta el límite también en A4/U4. Debe detectarse en `I-CAP-c6-pending-full`, que
    esperaría `OK` y recibe `ENTITLEMENT_LIMIT`.

## 10. C8

- **Entrada:** estudiante S, clase K, inscripción E.
- **Bloqueos** (DA-1): **R2 C del perfil de S** (si `S.user_id` no es nulo) → R3 X S → R4 C K → R7 X E → HOLD.
  - `S.user_id` se descubre sin bloqueo (inmutable; la guardia rechaza su cambio).
  - El orden es ascendente: R2 < R3.
- **Orden de evaluación:**
  1. E existe y es de (K, S); si no → `NOT_FOUND`. S es de estudiante; si no → `NOT_FOUND`.
  2. S `active` o `pending`; si no (`removed`, `suspended`, anonimizada) → `NOT_FOUND` (sin cambios respecto a v0.3.7 H15).
  3. E `pending`; si no → `INVALID_STATE_TRANSITION` (R-2).
  4. **Precondición del perfil** (DA-1): si S está `pending`, el perfil **debe estar `active`**. Si está `provisioned` →
     **`INVALID_STATE_TRANSITION`**: la cuenta no está activada y aprobar no puede activar una membresía de un perfil sin
     activar. Si S está `active`, el perfil no se consulta.
  5. **Escritura:** E → `active`; si S está `pending`, S → `active`.

| # | Perfil | S | E | Resultado | Cat. | Escrituras | Estado final |
|---|---|---|---|---|---|---|---|
| C8-1 | active | active | pending | `OK` | T | e U | S active, E active |
| C8-2 | active | **pending** | pending | `OK` | T | e U, m U | S active, E active |
| C8-3 | **provisioned** | pending | pending | **`INVALID_STATE_TRANSITION`** | E | — | Sin cambios (V13 se conserva) |
| C8-4 | — | active o pending | active o removed | `INVALID_STATE_TRANSITION` | E | — | Sin cambios |
| C8-5 | — | removed, suspended o anonimizada | — | `NOT_FOUND` | E | — | Sin cambios |
| C8-6 | — | — | E de otra (K, S) o inexistente | `NOT_FOUND` | E | — | Sin cambios |
| C8-7 | provisioned | pending | pending, **al límite o con límite nulo** | `INVALID_STATE_TRANSITION` (no consulta la capacidad; Δcap = 0) | E | — | — |
| C8-8 | active | pending | pending, al límite o con límite nulo | `OK` (Δcap = 0) | T | e U, m U | — |

**¿Es alcanzable C8-3?**

- Con las operaciones modeladas, **no**. Una inscripción `pending` de una membresía `pending` solo la crea C6 (perfil `active`). B5
  no crea inscripciones, y M1 con `klass` sobre una membresía `pending` es E.
- Pero el estado **cumple V13 y V14**: no es corrupción. Por eso C8 lo **define** como un rechazo de negocio (no `INTERNAL`). La
  prueba lo prepara con datos válidos.

**Serialización** (perfil leído por C8 frente a B7, que lo activa por **otra** membresía del mismo usuario):

- **R-C8-B7:** usuario U `provisioned`, con S1 `pending` en O1 (E `pending` en K1) y S2 `pending` en O2, con una invitación de
  activación en K2.
  - **Orden A** (C8 retiene): C8 → `INVALID_STATE_TRANSITION`; B7 espera en R2 X → `OK`.
  - **Orden B** (B7 retiene): C8 espera en R2 C; relee el perfil `active` → `OK` (S1 y E activas).
  - **Carrera:** el orden de *commit* tiene que ser coherente con el resultado.
  - **MUT-C8-R2** (C8 sin R2) debe detectarse por la espera ausente, el resultado o el orden de *commit*.

**Ninguna ruta de C8 deja un perfil `provisioned` con una membresía `active`:** C8 solo activa S si el perfil está `active`, leído
bajo R2 C. Ningún perfil vuelve a `provisioned`: no hay ninguna transición `active` → `provisioned`, y B5 solo crea perfiles
nuevos.

## 11. Otras operaciones

### 11.1 M1 (interna)

- **Bloqueos:** R1 C → [R1² X si es estudiante] → R2 C → ranura X → R3 X {viva, nueva} → [R4 C → R7 X] → HOLD.
- **Perfil:** `target active` exige `active`; `target pending` admite `provisioned` o `active`.

| Viva (org, usuario, rol) | `target` | Resultado | Cat. | Δcap |
|---|---|---|---|---|
| ninguna o anonimizada | active / pending | `CREATED` | T | +1 |
| removed | active / pending | `REACTIVATED` | T | +1 |
| suspended | **active** | `REACTIVATED` | T | +1 |
| **suspended** | **pending** | **`INVALID_STATE_TRANSITION`** (DA-6): una membresía suspendida puede conservar inscripciones `active`, y pasarla a `pending` violaría V14 | E | 0 |
| active | cualquiera | `ALREADY_MEMBER` | I | 0 |
| pending | cualquiera | `ALREADY_MEMBER` (M1 nunca activa) | I | 0 |

**Con `klass`:**

- La membresía final debe estar `active`; si la viva es `pending` → `INVALID_STATE_TRANSITION` (DA-7).
- `klass` con `target pending` → `VALIDATION_FAILED`.
- Categoría compuesta: T si cambia cualquier parte; I si las dos partes son idempotentes.

**Traducción de M1** (R-3):

- B5: `CREATED` → `OK`; `PROFILE_INVALID` → `VALIDATION_FAILED`; `ORG_UNAVAILABLE` → `ORG_UNAVAILABLE`; capacidad →
  `ENTITLEMENT_LIMIT` / `INTERNAL`.
- C6: todo error de M1 → `CODE_INVALID`, salvo la capacidad (`ENTITLEMENT_LIMIT` / `INTERNAL`).

### 11.2 Resto

| Operación | Contrato v0.3.8 |
|---|---|
| B3 (X2) | Exige estudiante `active`. Invitación: existe, `pending`, **no revocada, no vencida** (DA-2), de K y de S. Organización `active` (`ORG_UNAVAILABLE`). Clase `active` (si no → `INVITATION_INVALID`, sin consumir). Éxitos T (invitación → `accepted`) |
| C7 (H24) | Inexistente, ajena activa o ajena archivada → el mismo `NOT_FOUND`; propia archivada → `CLASS_ARCHIVED`; transiciones D2 |
| F1 (X4) | Relaciones → `NOT_FOUND`; membresía `pending`/`removed` → `NOT_FOUND`; `suspended` → `ACCOUNT_SUSPENDED`; organización → `ORG_UNAVAILABLE`; inscripción no activa → `NOT_FOUND`; clase archivada o actividad no publicada → `ASSIGNMENT_UNAVAILABLE`. Los rechazos llegan a HOLD después de los bloqueos |
| C1, C4 (H25, H26) | Profesor de la organización; C4 `ALREADY_ASSIGNED` (I) |
| C3, ARCHIVE (H26) | `NOT_FOUND` / `FORBIDDEN` / `TEACHER_INVALID` / `INVALID_STATE_TRANSITION` / `OK` |
| TURN_END (X5) | `OK` / `ALREADY_COMMITTED` / `TURN_EXPIRED` / `NOT_FOUND` |
| ORG_UPDATE | R1 X; estado y modo; no cambia `max_students` |
| **REVOKE_INV** (DA-2) | Auxiliar (B2): R6 X de la invitación; `pending` → `revoked` (`OK`); otro estado → `INVALID_STATE_TRANSITION`; inexistente → `NOT_FOUND` |
| **REVOKE_CODE** (DA-5) | Auxiliar (C5 revocar): R6 X del código; `active` → `revoked` (`OK`); ya revocado → `INVALID_STATE_TRANSITION`; inexistente → `NOT_FOUND` |
| UNENROLL, E8a | Sin cambios de contrato |

## 12. Protocolo de bloqueos, guardia, restricciones permanentes, roles y aislamiento

### 12.1 Bloqueos y guardia de coordinación

| Operación | Secuencia hasta HOLD |
|---|---|
| B5 | R1 C → R1² X → R2 X (nuevo) → ranura X → R3 X |
| M1 | R1 C → [R1² X] → R2 C → ranura X → R3 X → [R4 C → R7 X] |
| C6 | R1 C → [R1² X si el modo no es `invite_only`] → R2 C → ranura X → R3 X → R4 C → R6 X → R7 X; código inexistente: solo R6 X |
| B3 | R1 C → R3 X → R4 C → R6 X → R7 X |
| B7 | R1 C → R2 X → R3 X → R4 C → R6 X → R7 X (sin bloqueos nuevos) |
| C8 | R2 C → R3 X → R4 C → R7 X |
| C7 | R3 C → R4 C → R7 X |
| UNENROLL | R3 C → R4 C → R7 X |
| F1 | R1 C → R3 C → R4 C → R5 C → R7 C → [R8 X] |
| E8a | Sin cambios |
| C1 | R1 C → R3 C |
| C3, ARCHIVE, C4 | R3 C → R4 X |
| TURN_END | R8 X → R9 X |
| ORG_UPDATE | R1 X |
| REVOKE_INV, REVOKE_CODE | R6 X |

**Ausencia de ciclos:** todas las secuencias son ascendentes, y los descubrimientos sin bloqueo leen columnas inmutables. Las
restricciones permanentes (§12.2) **no toman bloqueos** de aviso ni de fila, así que no añaden aristas de espera. La comprobación
de la clave foránea sigue igual que en `bbfeaee`.

**Guardia** (`pocg_guard`, denegación por defecto, solo con `pocg.guard = 'on'`):

- **Comprueba** que la transacción **ya posee** los bloqueos de aviso: `pocg_has_key` consulta `pg_locks` con `pid =
  pg_backend_pid() AND granted` (`guard_advisory.sql:10-16`).
- **No los adquiere.** Si faltan → PX001.
- Su función es la **coordinación**: verificar que cada operación sigue el protocolo, para la linealizabilidad y la cobertura de
  bloqueos. **No es una garantía de integridad**: `pocg.guard` es un parámetro de sesión que cualquier rol puede cambiar
  (`behaviors.py:13` lo desactiva con `SET LOCAL`).

| Tabla y operación | La guardia exige |
|---|---|
| `profiles` INSERT | R2 X del id nuevo; **G-V13a**: `NEW.account_status = 'provisioned'` (regla de **creación de B5**; no forma parte de la garantía de V13, H-5) |
| `profiles` UPDATE | R2 X; sin cambio de identidad; **G-V13b**: solo `provisioned` → `active` (coordinación de B7; la integridad la da T-V13-1) |
| `memberships` INSERT/UPDATE | Lo de la revisión 5 (ranura, R3 X, R1² X, identidad, K-2) y **G-V13c, sin cambios**: si `NEW.user_id` no es nulo y la fila está viva y no `pending`, la transacción **posee** R2 (C/X) del perfil **y** el perfil no está `provisioned`. La comprobación del valor es **redundante** con T-V13-2, que se ejecuta antes (orden de nombres, §12.2). Se conserva como defensa en profundidad y para detectar MUT-V13-PERM-OFF en las sesiones con guardia |
| `organizations`, `class_join_codes`, `invitations`, `class_enrollments` | Sin cambios respecto a la revisión 5 |

**Orden dentro de B7:** primero el perfil, después S (§6.2.3, paso 12).

**H-10 / E-9: evaluado y no adoptado.**

- Limitar la exigencia de R2 de G-V13c a las transiciones **hacia** el conjunto prohibido eliminaría la comprobación en
  `removed`/`suspended` → `active` (reactivación de M1).
- Hoy esa comprobación es la que da cobertura a la omisión «M1 sin R2» en esa ruta: COV-omisiones y D1b.
- En `bbfeaee` no existe ninguna escritura de membresía que mantenga un estado vivo no `pending` sin cambiarlo. Por tanto, la
  limitación no aporta nada hoy y **reduce la cobertura**.
- G-V13c se conserva tal cual. **Cuando se modele A4** (suspender o retirar una membresía `active`), habrá que reevaluarlo.

### 12.2 Restricciones permanentes de V13 (T-V13-1, T-V13-2)

**SQL de referencia propuesto, no ejecutado ni aplicado.**

- **No** está en el repositorio, **no** se ha compilado ni probado en ninguna instancia.
- Usa los nombres reales de `bbfeaee` (`profiles.id`, `profiles.account_status`, `memberships.user_id`, `memberships.status`,
  `memberships.anonymized_at`) y los valores aprobados para v0.3.8 (X1: `provisioned`; membresía `pending`).

```sql
-- SQL DE REFERENCIA PROPUESTO — NO EJECUTADO NI APLICADO (revisión 7: VOLATILE explícito)
-- Se instala en cada esquema de ejecución, DESPUÉS de schema.sql y ANTES de guard_advisory.sql,
-- por el rol PROPIETARIO (pocg_owner, §12.3), con search_path = <esquema de la ejecución>.

-- T-V13-1: un perfil no vuelve a 'provisioned' y su id es inmutable.
CREATE FUNCTION pocg_v13_profile_check() RETURNS trigger
  LANGUAGE plpgsql
  VOLATILE          -- explícito (revisión 7): ver «Volatilidad e instantáneas»
  SECURITY INVOKER
  SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
  -- Solo se instala para UPDATE (ver el CREATE TRIGGER). OLD y NEW no son nulos.
  IF NEW.id IS DISTINCT FROM OLD.id THEN
    RAISE EXCEPTION 'V13: profiles.id es inmutable'
      USING ERRCODE = '23514', CONSTRAINT = 'v13_profile_id_immutable',
            DETAIL = format('old=%s new=%s', OLD.id, NEW.id);
  END IF;
  IF NEW.account_status = 'provisioned'
     AND OLD.account_status IS DISTINCT FROM 'provisioned' THEN
    RAISE EXCEPTION 'V13: un perfil no puede volver a provisioned'
      USING ERRCODE = '23514', CONSTRAINT = 'v13_profile_no_return_to_provisioned',
            DETAIL = format('profile=%s old=%s', OLD.id, OLD.account_status);
  END IF;
  RETURN NEW;
END
$$;

CREATE TRIGGER pocg_a_v13_profile
  BEFORE UPDATE ON profiles
  FOR EACH ROW EXECUTE FUNCTION pocg_v13_profile_check();

-- T-V13-2: ninguna membresía viva y no 'pending' de un perfil que no esté 'active'.
CREATE FUNCTION pocg_v13_membership_check() RETURNS trigger
  LANGUAGE plpgsql
  VOLATILE          -- explícito (revisión 7): ver «Volatilidad e instantáneas»
  SECURITY INVOKER
  SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
  st text;
BEGIN
  -- Fuera del conjunto prohibido: no se consulta nada.
  IF NEW.user_id IS NULL OR NEW.anonymized_at IS NOT NULL OR NEW.status = 'pending' THEN
    RETURN NEW;
  END IF;
  -- Tabla calificada con el esquema de la tabla que dispara el trigger (profiles está en el mismo
  -- esquema): ni search_path ni pg_temp pueden sustituirla.
  EXECUTE format('SELECT p.account_status FROM %I.profiles AS p WHERE p.id = $1', TG_TABLE_SCHEMA)
    INTO st
    USING NEW.user_id;
  -- Lista de permitidos: solo 'active' habilita una membresía viva no pending.
  -- NULL (perfil inexistente o no visible) y cualquier otro valor fallan cerrados.
  IF st IS NULL THEN
    RAISE EXCEPTION 'V13: perfil inexistente o no visible para la membresia'
      USING ERRCODE = '23514', CONSTRAINT = 'v13_profile_unknown',
            DETAIL = format('membership=%s user=%s status=%s', NEW.id, NEW.user_id, NEW.status);
  ELSIF st <> 'active' THEN
    RAISE EXCEPTION 'V13: membresia viva no pending de un perfil no activo'
      USING ERRCODE = '23514', CONSTRAINT = 'v13_provisioned_profile',
            DETAIL = format('membership=%s user=%s status=%s profile=%s', NEW.id, NEW.user_id, NEW.status, st);
  END IF;
  RETURN NEW;
END
$$;

CREATE TRIGGER pocg_a_v13_membership
  BEFORE INSERT OR UPDATE ON memberships
  FOR EACH ROW EXECUTE FUNCTION pocg_v13_membership_check();

REVOKE ALL ON FUNCTION pocg_v13_profile_check() FROM PUBLIC;
REVOKE ALL ON FUNCTION pocg_v13_membership_check() FROM PUBLIC;
```

| Aspecto | Especificación |
|---|---|
| Eventos | T-V13-1: **BEFORE UPDATE** de fila en `profiles`. T-V13-2: **BEFORE INSERT OR UPDATE** de fila en `memberships`. También se ejecutan en `INSERT … ON CONFLICT DO UPDATE`, `MERGE` y `COPY FROM` (disparadores de fila). **No** se ejecutan en TRUNCATE (que no puede crear el estado) ni en DELETE |
| T-V13-1 en INSERT | **No hace falta para V13**: un perfil recién insertado no tiene membresías (clave foránea, H-5). Que un perfil nazca `provisioned` es una regla de B5 (G-V13a, guardia). Así, los fixtures que insertan perfiles `active` siguen siendo válidos |
| Predicados | T-V13-1: `NEW.id IS DISTINCT FROM OLD.id`; `NEW.account_status = 'provisioned' AND OLD.account_status IS DISTINCT FROM 'provisioned'`. T-V13-2: actúa si `NEW.user_id IS NOT NULL AND NEW.anonymized_at IS NULL AND NEW.status <> 'pending'`; rechaza si `account_status` del perfil **no es `active`** |
| NULL | `account_status` y `status` son NOT NULL (esquema). `NEW.user_id` nulo (membresías sin perfil en los fixtures, por ejemplo S2 y S3) → fuera de V13; la regla no actúa. Perfil no encontrado → `st` nulo → rechazo |
| Perfil inexistente o ilegible | Rechazo cerrado (`v13_profile_unknown`). Si falta SELECT sobre `profiles` → el error 42501 de la propia SELECT se propaga y la escritura se aborta |
| SQLSTATE | **23514** (`check_violation`), con nombre de restricción `v13_*` en `CONSTRAINT`. Distingue: 23514 + `v13_*` = restricción permanente (esperado en las pruebas negativas); **PX001** = guardia; **42501** = permisos; **23503** = clave foránea |
| Orden con la guardia | PostgreSQL ejecuta los disparadores BEFORE de fila del mismo evento **por orden alfabético de nombre**. `pocg_a_v13_*` < `pocg_guard`, así que la restricción permanente actúa antes. Con la guardia activa, una violación del **valor** da 23514; una falta de **bloqueo** con el valor correcto da PX001 |
| SECURITY INVOKER (no DEFINER) | En la PoC no hay RLS, y el rol de operaciones ya tiene SELECT sobre `profiles`, que necesita para sus propias operaciones. INVOKER no eleva privilegios: si el invocador no puede leer el perfil, la escritura falla cerrada |
| Seguridad del `search_path` | `SET search_path = pg_catalog, pg_temp` en la función (`pg_temp` al final; `pg_catalog`, explícito y primero) y `profiles` calificada con `TG_TABLE_SCHEMA`. Una tabla temporal `profiles` o un `search_path` manipulado por la sesión no la sustituyen |
| RLS futuro (Supabase) | Si `profiles` tiene RLS que oculta filas al rol que escribe, INVOKER fallaría cerrado y rechazaría escrituras **legítimas**. Entonces haría falta `SECURITY DEFINER`, con propietario dedicado sin login, `search_path` fijado, nombres calificados, `REVOKE EXECUTE FROM PUBLIC` y lógica mínima. **Decisión pendiente para el gate de Supabase** (§19.4); no se adopta ahora |
| **Volatilidad e instantáneas** (revisión 7) | Las dos funciones se declaran **`VOLATILE` de forma explícita**. Es la categoría por defecto, pero el razonamiento de visibilidad depende de ella, así que no se deja implícita. **[Doc PG]** Según la documentación (no comprobado empíricamente): (1) una función `VOLATILE` obtiene una **instantánea nueva al comienzo de cada consulta** que ejecuta, mientras que `STABLE`/`IMMUTABLE` usan la de la consulta que la llama; (2) las sentencias SQL de una función `VOLATILE` ven **todos los cambios hechos hasta ese momento** en la transacción, incluidos los de filas ya procesadas por la sentencia que dispara; con `STABLE`/`IMMUTABLE` no verían los cambios de la sentencia que llama; (3) en un disparador BEFORE de fila, el cambio de la fila que lo dispara aún no es visible |
| Relación entre instantáneas (READ COMMITTED) | **[Doc PG + Diseño; no probado]** (a) La sentencia W que dispara tiene su propia instantánea, tomada al empezar W. (b) El SELECT dinámico de T-V13-2 toma una instantánea **posterior**, al empezar el SELECT: ve los commits ocurridos hasta ese instante, aunque sean posteriores al inicio de W. (c) **Escrituras propias de B7:** B7 actualiza P en una sentencia **anterior** a la de S (`ops.py:512` y `513`, [Código]), así que el SELECT ve P `active` aunque B7 no haya confirmado. (d) **Commits concurrentes:** si B7 confirmó antes del SELECT, se ve `active` (permite, correcto por el lema 1); si no, se ve `provisioned` (rechazo conservador). Ningún orden permite una fila prohibida nueva: es el lema 3. Con `STABLE`, (b) y (c) cambiarían: la lectura usaría la instantánea de W, y el rechazo conservador sería más frecuente. Seguiría sin permitir una fila prohibida, pero **no** es el diseño propuesto |
| En REPEATABLE READ (no permitido por DR6-2) | **[Doc PG]** La instantánea es la de la transacción: el SELECT no ve commits posteriores a la primera sentencia, pero sí las escrituras propias. Solo produce rechazos conservadores (§6.2.2) |
| Pruebas | `pos-activate` (escritura propia), R-B7-UNGUARDED órdenes A, A′ y B (commit concurrente antes y después), `vol-check` (INT-V13-perm: `provolatile = 'v'`). **Ninguna ejecutada** |
| Efecto en escrituras legítimas | Ver §12.5 |
| Dependencias de permisos | El propietario crea las funciones y los disparadores. El invocador necesita SELECT sobre `profiles`. No hace falta EXECUTE para el invocador: no se llaman directamente. Que PostgreSQL 16 compruebe EXECUTE al **disparar** está **no verificado**; se verifica en INT-V13-perm, y si lo comprueba se concede EXECUTE solo a `pocg_app` y `pocg_fixture` |

### 12.3 Roles y privilegios (DR6-1)

**Estado real en `bbfeaee`:**

- [Código] Hay un único rol de aplicación, `pocg_test`: `LOGIN NOSUPERUSER NOBYPASSRLS` (`pg_start.sh:48`), miembro de
  `pg_monitor` (`pg_start.sh:51`). **No es superusuario.**
- [Código] **Sí es propietario** de los objetos protegidos: de la base de datos `pocg` (`CREATE DATABASE pocg OWNER pocg_test`,
  `pg_start.sh:50`) y de cada esquema (`CREATE SCHEMA … AUTHORIZATION pocg_test` en `harness.py:125`, `coverage.py:507`,
  `int19.py:128, 151, 178`). Como `harness.setup_schema` ejecuta `schema.sql` y `guard_advisory.sql` conectado como
  `pocg_test`, también es propietario de las tablas, las funciones y los disparadores.
- [Código] Referencias a `pocg_test` en el código (12): `pg_start.sh:47, 48, 50, 51`; `config.py:4` (`DSN`, sobrescribible
  con la variable de entorno `POCG_DSN`); `harness.py:125`; `coverage.py:507`; `int19.py:128, 151, 178`; pgbench en
  `starvation.py:136` y `tools/xaudit_dynamic.py:500` (`-U pocg_test`).
- Lo usan las operaciones, los fixtures, `truncate()`, la instalación del esquema y pgbench.
- El superusuario `postgres` (`ADMIN_DSN`) solo crea y borra esquemas.

**Consecuencia:** no hace falta ser superusuario para eludir T-V13. Como **propietario**, `pocg_test` puede `ALTER TABLE …
DISABLE TRIGGER`, `DROP TRIGGER`, `CREATE OR REPLACE FUNCTION` (sustituir la función del disparador) y `TRUNCATE`. **Hoy,
cualquier sesión de operaciones puede eludir cualquier disparador**, así que la condición de aceptación **no se cumple sin
separar roles** y no se cumplirá hasta ejecutar las pruebas de §12.3.2.

**Roles propuestos (DR6-1):**

| Capacidad | `pocg_owner` (propietario) | `pocg_app` (operaciones) | `pocg_fixture` (datos de prueba) | `postgres` (administración) |
|---|---|---|---|---|
| Login | **NOLOGIN**; se usa con `SET ROLE` desde la instalación | LOGIN | LOGIN | LOGIN (superusuario) |
| Propiedad de la base de datos, los esquemas, las tablas, las funciones y los disparadores | **Sí** | **No** | No | — |
| Miembro de `pocg_owner` | — | **No** | **No** | (superusuario) |
| SUPERUSER / REPLICATION / BYPASSRLS / CREATEROLE / CREATEDB | No | **No** | No | Sí |
| `USAGE` sobre el esquema | Sí | Sí | Sí | — |
| `CREATE` sobre el esquema o la base de datos | Sí | **No** | No | — |
| SELECT, INSERT, UPDATE en las tablas | Sí | **Sí** (lo que necesitan las operaciones) | Sí | — |
| DELETE, TRUNCATE | Sí | **No** (ninguna operación borra; la guardia deniega DELETE) | Sí (reinicio entre iteraciones) | — |
| `TRIGGER` y `REFERENCES` sobre las tablas | Sí | **No** | No | — |
| ALTER TABLE / DISABLE TRIGGER / DROP TRIGGER | Sí (propietario) | **No** (no es propietario) | No | Sí |
| Crear o sustituir funciones | Sí | **No** (no es propietario ni tiene CREATE) | No | Sí |
| `SET session_replication_role` | No | **No** (parámetro SUSET) | **Sí**, mediante `GRANT SET ON PARAMETER session_replication_role` (PostgreSQL 15+; **no verificado en esta instancia**) | Sí |
| `SET pocg.guard` | — | Sí: **no se puede impedir** (parámetro personalizado). Por eso V13 no depende de él | Sí | Sí |
| TEMPORARY en la base de datos | — | Sin necesidad; recomendado **revocar**. No es imprescindible para T-V13-2: `search_path` está fijado y la tabla, calificada | Opcional | — |
| EXECUTE de las funciones del protocolo (`pocg_alock`, `pocg_akey*`, `pocg_clock`, `pocg_has_*`) | Sí | Sí | Sí | — |
| `pg_monitor` | — | **No** (revisión 7): no lo necesita la guardia, que solo consulta los bloqueos de su propio `pid`. **[Pendiente]** Comprobar que `pg_locks` sigue mostrando los bloqueos propios sin `pg_monitor` (caso `guard-nomonitor`) | — | — |
| `pocg_inject` (solo con DR6-3b, §12.3.3) | — | **No es miembro** | **No es miembro** | — |

**Uso:**

- Las operaciones y pgbench se conectan como `pocg_app`, con guardia en las sesiones de operación.
- Los fixtures y `truncate()` se conectan como `pocg_fixture`, **sin** `replica`.
- La inyección explícita de corrupción la hace `pocg_fixture` (DR6-3) o `pocg_inject` (DR6-3b, recomendada), según §12.3.3.
- La instalación del esquema la hace el administrador con `SET ROLE pocg_owner`.

**Nunca** se concede a `pocg_app` el parámetro `session_replication_role` ni la pertenencia a `pocg_owner`, `pocg_fixture` o
`pocg_inject`.

**Condición de aceptación** (reformulada en la revisión 7). Una sesión normal de `pocg_app` con permisos de escritura y
`pocg.guard = 'off'` **no puede introducir una violación nueva de V13**. No se le exige reparar la corrupción preexistente (caso d
del teorema). Se cumpliría por esta cadena:

1. T-V13-1/2 se ejecutan: `pocg_app` no puede desactivarlos ni sustituirlos. No es propietario ni superusuario, no es miembro de
   ningún rol que lo sea, no puede hacer `SET ROLE` a ninguno, no tiene `TRIGGER` y no puede activar `replica` (§12.3.2).
2. Impiden toda violación nueva (teorema de preservación, §6.2.2).
3. `pocg_app` no puede borrar perfiles (lema 2), y nadie los borra ni los recrea con operaciones en curso (H5).
4. Para afirmar «V13 se cumple», no solo «no empeora», hace falta además V13-INI (DR7-1).

**No se da por demostrada.** Se demostrará con INT-V13-perm (§22.2), incluidas las comprobaciones de roles de §12.3.2, en la
futura fase de implementación. **Ninguna se ha ejecutado.**

#### 12.3.1 Retirada de `pocg_test` (cierre documental de DR6-1)

**[Diseño]** Procedimiento propuesto. Lo ejecuta el superusuario al implementar; **no se ha ejecutado**.

1. Crear `pocg_owner` (NOLOGIN), `pocg_app`, `pocg_fixture` y, con DR6-3b, `pocg_inject`, con los atributos de la tabla de
   arriba.
2. `ALTER DATABASE pocg OWNER TO pocg_owner`.
3. **Esquemas de ejecución:** se crean y se borran en cada ejecución (`harness.py:125`). Con el cambio, se crean `AUTHORIZATION
   pocg_owner` y la instalación los rellena con `SET ROLE pocg_owner`. No hay objetos antiguos que migrar.
4. **Objetos residuales de ejecuciones anteriores:** en **cada** base de datos del clúster (`pocg` y `postgres`),
   `REASSIGN OWNED BY pocg_test TO pocg_owner` y después `DROP OWNED BY pocg_test`, que revoca los privilegios residuales y los
   privilegios por defecto (`pg_default_acl`) del rol.
5. **Login y privilegios residuales:** `DROP ROLE pocg_test`, que también elimina la pertenencia a `pg_monitor`. Se recomienda
   eliminarlo en vez de dejarlo `NOLOGIN`, porque así **todo DSN, script o variable de entorno que siga usando `pocg_test` falla
   al conectar** (falla cerrada). Si no se puede eliminar, la alternativa es `ALTER ROLE pocg_test NOLOGIN` + `REVOKE pg_monitor`
   + el paso 4, y comprobar que no conserva propiedad ni privilegios.
6. **DSN:** `config.py` define tres DSN (`pocg_app`, `pocg_fixture` y, con DR6-3b, `pocg_inject`). pgbench usa `-U pocg_app`
   (`starvation.py:136`, `tools/xaudit_dynamic.py:500`). `POCG_DSN` sigue pudiendo sobrescribirse, así que el arnés comprueba en
   **cada** conexión `current_user` y `session_user` (caso `dsn-*`).

**Riesgo residual:** un superusuario o un administrador puede volver a crear `pocg_test` o conceder privilegios después de la
instalación. Queda fuera del modelo de amenaza, pero las comprobaciones `role-*` y `own-*` se ejecutan **al comienzo de cada
batería**, no solo una vez.

#### 12.3.2 Comprobaciones de la separación (se incorporan a INT-V13-perm)

**SQL de referencia propuesto, no ejecutado ni aplicado.** Lo ejecuta el administrador (o un rol observador de solo lectura) en
el esquema de la ejecución. Cada consulta debe devolver el resultado esperado; si no, la batería es **ARNÉS INVÁLIDO**.

```sql
-- SQL DE REFERENCIA PROPUESTO — NO EJECUTADO NI APLICADO
-- R1. pocg_app no es miembro (directo o transitivo) de ningún rol privilegiado, ni puede hacer SET ROLE a ellos.
--     'SET' como privilegio de pg_has_role existe desde PostgreSQL 16 [Doc PG; no comprobado en esta instancia].
SELECT r AS rol, pg_has_role('pocg_app', r, 'MEMBER') AS member,
       pg_has_role('pocg_app', r, 'USAGE')  AS usage,
       pg_has_role('pocg_app', r, 'SET')    AS can_set
FROM unnest(ARRAY['pocg_owner','pocg_fixture','pocg_inject','postgres','pocg_test']) AS r
WHERE EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r);
-- Esperado: todas las columnas = false.  (La misma consulta para pocg_fixture sobre pocg_owner y pocg_inject.)

-- R2. Atributos de los roles de aplicación.
SELECT rolname, rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls
FROM pg_roles WHERE rolname IN ('pocg_app','pocg_fixture','pocg_inject');
-- Esperado: todos false.   Y: SELECT count(*) FROM pg_roles WHERE rolname = 'pocg_test'  →  0.

-- R3. Propiedad: ningún objeto del esquema pertenece a otro rol que no sea pocg_owner.
SELECT 'schema' AS k, nspname AS obj, pg_get_userbyid(nspowner) AS owner FROM pg_namespace WHERE nspname = current_schema()
UNION ALL
SELECT 'rel', relname, pg_get_userbyid(relowner) FROM pg_class WHERE relnamespace = current_schema()::regnamespace
UNION ALL
SELECT 'func', proname, pg_get_userbyid(proowner) FROM pg_proc WHERE pronamespace = current_schema()::regnamespace;
-- Esperado: owner = 'pocg_owner' en todas las filas.  Y: datdba de 'pocg' = pocg_owner.

-- R4. Privilegios que permitirían eludir T-V13.
SELECT t, has_table_privilege('pocg_app', t, 'TRIGGER')    AS trg,
          has_table_privilege('pocg_app', t, 'DELETE')     AS del,
          has_table_privilege('pocg_app', t, 'TRUNCATE')   AS trn,
          has_table_privilege('pocg_app', t, 'REFERENCES') AS ref
FROM unnest(ARRAY['profiles','memberships']) AS t;                       -- Esperado: todo false.
SELECT has_schema_privilege('pocg_app', current_schema(), 'CREATE'),
       has_database_privilege('pocg_app', current_database(), 'CREATE'); -- Esperado: false, false.

-- R5. Disparadores habilitados y funciones como se especifican.
SELECT tgname, tgenabled FROM pg_trigger
WHERE tgname IN ('pocg_a_v13_profile','pocg_a_v13_membership') AND NOT tgisinternal;   -- Esperado: 2 filas, tgenabled = 'O'.
SELECT proname, provolatile, prosecdef, proconfig FROM pg_proc
WHERE proname IN ('pocg_v13_profile_check','pocg_v13_membership_check')
  AND pronamespace = current_schema()::regnamespace;
-- Esperado: provolatile = 'v', prosecdef = false, proconfig contiene search_path=pg_catalog, pg_temp.

-- R6. Quién puede activar replica.
SELECT pg_get_userbyid(g.grantee) AS rol, g.privilege_type
FROM pg_parameter_acl a, aclexplode(a.paracl) g
WHERE a.parname = 'session_replication_role';
-- Esperado: solo pocg_inject (DR6-3b) o solo pocg_fixture (DR6-3); nunca pocg_app.
```

**Pruebas activas** (además de la lectura del catálogo, porque el catálogo puede no reflejar algo que no se ha previsto): ver los
casos `role-*`, `own-*` y `dsn-*` de INT-V13-perm (§22.2).

**Análisis estático (al implementar):** ninguna aparición de `pocg_test` en el código fuera de `docs/` y del procedimiento de
retirada; el DSN de inyección solo aparece en la función de inyección.

**No se da por demostrada la separación** hasta ejecutar estas comprobaciones en la fase de implementación.

#### 12.3.3 Evaluación de `pocg_fixture` y de la inyección de corrupción (DR6-3 frente a DR6-3b)

`session_replication_role = replica` desactiva los disparadores de usuario, **incluidas las comprobaciones de claves foráneas**
(que son disparadores internos), T-V13-1/2 y la guardia. **[Doc PG; no comprobado en esta instancia.]**

| Criterio | **DR6-3**: un solo rol (`pocg_fixture`) para fixtures, reinicio e inyección | **DR6-3b**: `pocg_fixture` (fixtures y reinicio, sin `replica`) + `pocg_inject` (solo inyección) |
|---|---|---|
| Quién puede eludir T-V13 y las claves foráneas | Toda conexión de fixtures y de `truncate()` | Solo la conexión de inyección |
| Error típico que habilita | Un `SET` sin `LOCAL`, o una conexión reutilizada después de una inyección, deja en `replica` las escrituras ordinarias de fixtures: los datos base se crean **sin** T-V13 ni claves foráneas y nadie lo nota, salvo V13-INI (que solo cubre V13) | El mismo error solo afecta a la conexión de inyección, que se abre y se cierra en cada inyección |
| Los fixtures ordinarios pasan por T-V13 y las claves foráneas | Solo si nadie se equivoca | **Siempre** (`pocg_fixture` no tiene el `GRANT SET`) |
| Coste | Un rol menos | Un rol, un DSN y una función de inyección más |
| Hallazgo que lo motiva | [Código] `mix.py:147-148` crea, en `bbfeaee`, un perfil `pending` con una membresía **`suspended`**. Con X1 ese perfil será `provisioned` y la fila violaría V13. Con DR6-3b, T-V13-2 lo **rechaza** y el defecto aparece; con DR6-3 y un `replica` olvidado, pasaría | Ídem |

**Recomendación: DR6-3b.** **No sustituye a DR6-3 sin tu aprobación**: las dos quedan en §20.

**Privilegios de `pocg_inject` (DR6-3b):** LOGIN; `USAGE` sobre el esquema; `SELECT`, `INSERT` y `UPDATE` solo sobre las tablas
que inyectan las pruebas (`profiles`, `memberships`, `class_enrollments`, `invitations`, `class_join_codes`); **sin** DELETE,
TRUNCATE, TRIGGER, CREATE ni propiedad; `GRANT SET ON PARAMETER session_replication_role TO pocg_inject` (**no verificado**,
ND-3). No es miembro de ningún rol, ni nadie lo es de él.

**Procedimiento de inyección** (las dos variantes; obligatorio):

1. **Explícita:** una única función del arnés, `inject_corruption(spec)`, con conexión **dedicada** que abre y cierra en cada
   llamada. Ninguna otra parte del código usa el DSN de inyección (análisis estático).
2. **Transaccional:** `BEGIN; SET LOCAL session_replication_role = replica; <escrituras de spec>; COMMIT;`. Con `SET LOCAL`, el
   modo termina con la transacción. Antes del COMMIT se comprueba que `pg_stat_xact_user_tables` solo registra las filas de
   `spec`.
3. **Registrada:** el resultado de la prueba guarda `injected_with_replica = true`, el rol, las filas (tabla, id, columnas) y el
   instante.
4. **Comprobada después**, desde una conexión nueva sin `replica`: V13 (y la invariante que corresponda) devuelve **exactamente**
   las filas inyectadas; las demás invariantes, incluidas las claves foráneas comprobadas por consulta, siguen limpias; y
   `current_setting('session_replication_role') = 'origin'` en la conexión de la operación siguiente.

**Riesgo residual de DR6-3b:**

- `pocg_inject` sigue pudiendo escribir **cualquier** corrupción en **cualquier** esquema de la base de datos, incluidas
  violaciones de claves foráneas.
- Lo limitan el procedimiento (filas exactas comprobadas antes y después), el análisis estático del DSN y que solo se use en las
  pruebas de inyección.
- **No hay garantía de la base de datos** de que solo escriba lo previsto. Es un rol de prueba, fuera del modelo de amenaza.

**Riesgo residual si eliges DR6-3:** el anterior, más el de la fila «Error típico» de la tabla para **todas** las escrituras de
fixtures. La mitigación sería comprobar `session_replication_role = 'origin'` al comienzo de cada transacción de fixtures.

**Reinicio y truncado:** con las dos variantes los hace `pocg_fixture` sin `replica`. `DELETE` o `TRUNCATE` no pueden introducir
una violación de V13: quitar membresías nunca crea un par, y borrar un perfil con membresías confirmadas falla por la clave
foránea. El único riesgo es el borrado y la recreación concurrentes, que excluye H5 (§6.2.2).

#### 12.3.4 Membresías con `user_id` nulo (DR7-2)

**Hechos [Código] en `bbfeaee`:**

- `memberships.user_id` es anulable (`schema.sql`).
- Los fixtures crean membresías **vivas y `active`** con `user_id` nulo:
  - `fixtures.py:23` (S2, S3);
  - `mix.py:51, 53`;
  - `starvation.py:299`;
  - `scenarios.py:302`;
  - `int19.py:184`;
  - `integrity.py:53`.
- **Ninguna operación** de `ops.py` escribe `user_id` nulo:
  - la única inserción de membresías es la de M1 (`ops.py:614`), que exige un perfil existente (`ops.py:590-592`,
    `PROFILE_INVALID`);
  - ningún UPDATE de `ops.py` cambia `user_id` (`ops.py:312, 325, 513, 610`).
- Con la guardia activa, cambiar `user_id` se deniega (`guard_advisory.sql:42`). Sin guardia, nada lo impide.

**Alcance de V13:** según la definición (§1), una membresía con `user_id` nulo **no** viola V13. **No** se cambia la definición.

**Lo que T-V13-2 sí garantiza sobre estas filas:** una membresía con `user_id` nulo solo puede afectar a V13 si se le asigna un
perfil. Asignarlo es un UPDATE con `NEW.user_id` no nulo, así que **T-V13-2 se ejecuta** y lo rechaza si la fila queda viva, no
`pending` y el perfil no está `active` (caso `neg-null-assign`, nuevo). **V13 se preserva.**

**Lo que no se garantiza:** `pocg_app` **puede** crear, sin guardia, membresías vivas `active` sin perfil. **No** viola V13. Puede
afectar a otras invariantes:

- al recuento de capacidad (V11), si cuenta membresías sin perfil;
- y a la coherencia de los datos en general.

Esas invariantes ya dependen de la guardia (§18.1, ND-6).

| Opción | Qué supone | Valoración |
|---|---|---|
| **(1) Limitación declarada de la PoC** (recomendada) | Se acepta y se documenta (§18.1, L-NULL). Análisis estático: ninguna operación escribe `user_id` nulo. Caso `pos-null-user` = permitido, registrado como «fuera de V13» | Coherente con el alcance de la PoC. No cambia V13 ni los fixtures |
| (2) Restricción **T-MEM-NULL** | Disparador permanente que rechace una membresía viva con `user_id` nulo salvo para `pocg_fixture` (comparando `current_user`) | Compatible con los fixtures actuales (escribirían como `pocg_fixture`). Pero depende del **nombre** del rol, una garantía más débil que la propiedad, y añade una regla que el maestro no define |
| (3) Otra garantía real del diseño | **No existe** para la creación. Solo existe la de asignación (T-V13-2), descrita arriba | — |

**Recomendación: (1).** Decisión **DR7-2**, pendiente de tu aprobación.

**Fuera del modelo de amenaza:**

- superusuario (`postgres`);
- quien pueda hacer `SET ROLE pocg_owner`;
- `pocg_fixture` mientras está en `replica`;
- cualquier rol con REPLICATION usado para replicación lógica;
- DDL;
- acceso al sistema de ficheros.

**No se afirma que las restricciones sean invulnerables frente a esos actores.**

### 12.4 Aislamiento (DR6-2)

**Requisito:** toda transacción de operación usa READ COMMITTED (§0).

**Dónde se aplica:**

- **inicio:** `BEGIN ISOLATION LEVEL READ COMMITTED` como **primera sentencia** de la transacción, antes de cualquier consulta o
  escritura, incluido el descubrimiento previo a los bloqueos. [Código] `ops.py:205`, antes de `ops.py:206`, con conexión
  `autocommit=True` (`db.py:15`). **[Doc PG]** El nivel de aislamiento no se puede cambiar después de la primera consulta de la
  transacción. Por eso se exige en el BEGIN y no con un `SET TRANSACTION` posterior;
- **conexión:** `default_transaction_isolation` (`db.py:10`, `pg_start.sh`);
- **comprobación previa al commit:** `transaction_isolation = 'read committed'` (§16);
- **pruebas:** los comportamientos C1 ya registran `isolation_seen` (`behaviors.py:88-90`); se añade **I-ISO-1** (§22).

**Por qué no REPEATABLE READ.** En REPEATABLE READ, la instantánea se fija en la **primera** sentencia de la transacción. En
varias operaciones esa primera sentencia es un **descubrimiento anterior a los bloqueos**. Las lecturas posteriores a la
adquisición del bloqueo verían entonces el estado **anterior** a la espera, lo que rompe el patrón «bloquear, luego leer»:

| Punto del protocolo | Qué se rompería |
|---|---|
| L_enr y `ensure_enrollment` (relectura bajo R7) | La relectura no vería la inscripción confirmada por quien tenía R7 |
| M1: ranura → descubrimiento de la membresía viva | No vería la membresía creada por el M1 anterior → duplicado (el índice único lo rechazaría con 23505: es un defecto) |
| C6: modo leído bajo R1 C; `use_count` bajo R6 X | Modo obsoleto; `use_count` obsoleto → exceso de usos (V12) |
| Capacidad: recuento bajo R1² X | Recuento obsoleto → exceso de capacidad (V11) |
| B7, C8, M1: perfil bajo R2 | Decisiones con un perfil obsoleto (para V13 solo serían rechazos conservadores, pero el resultado no sería linealizable) |
| E8a: P1/P2 bajo R3, R4 y R7 | Aplazamiento o anonimización con relaciones obsoletas |
| F1, TURN_END, el instante efectivo (T-1 a T-3) | Lecturas posteriores a la espera con una instantánea anterior |

**V13 no depende de READ COMMITTED** (§6.2.2). **La linealizabilidad y V11/V12 sí.** Hay que volver a verificarlo en el gate de
Supabase (§19.4).

### 12.5 Compatibilidad de T-V13-1/2 con las escrituras legítimas

| Operación o escritura | Fila | ¿T-V13-1? | ¿T-V13-2? | Resultado |
|---|---|---|---|---|
| B5 | INSERT perfil `provisioned`; INSERT membresía `pending` | No aplica (INSERT) | Sale sin consultar (`pending`) | Permitido |
| B7 | UPDATE perfil `provisioned` → `active`; **después** UPDATE S `pending` → `active` | Permitido (no vuelve a `provisioned`) | Lee P `active` (escritura propia) | Permitido. **Requisito:** perfil antes que S |
| C8-2 | UPDATE S `pending` → `active` con P `active` | — | Lee `active` | Permitido |
| C8-3 | Sin escrituras (P `provisioned`) | — | — | — |
| M1 `target active` (crear o reactivar) | INSERT/UPDATE → `active` con P `active` (M1 lo exige bajo R2) | — | `active` | Permitido |
| M1 `target pending` (crear o reactivar, también con P `provisioned`) | → `pending` | — | Sale sin consultar | Permitido |
| M1 `suspended` → `active` | P `active` | — | `active` | Permitido |
| C6 U1 (alta `active`) | INSERT `active`; C6 exige P `active` (G6) | — | `active` | Permitido |
| C6 A1–A3, U2, U3 (`pending`) | `pending` | — | Sale sin consultar | Permitido |
| **E8a** | UPDATE `status = 'removed'` **y** `anonymized_at` no nulo en **una sola** sentencia (`ops.py:312,325`) | — | Sale sin consultar (`anonymized_at` no nulo) | **Permitido**, también para una membresía de un perfil `provisioned` |
| Membresías con `user_id` nulo (fixtures S2, S3) | Cualquiera | — | Sale sin consultar | Permitido |
| Fixtures (`pocg_fixture`, sin `replica`) | Perfiles `active` + membresías `active` (`fixtures.py:21`, `mix.py:79,83,183`, …); perfil `pending` → `provisioned` **sin** membresía (`integrity.py:227`) | No aplica | `active` / no aplica | Permitido |
| **Fixture de B7 en la mezcla** (corrección documental de la revisión 7) | [Código] `mix.py:147-148`: perfil `pending` (→ `provisioned` con X1) **con membresía `suspended`**. La revisión 6 lo describía como «membresías `pending`»: **era un error** | — | **Rechaza (23514)**: la fila viola V13 | **Cambio obligatorio al implementar:** la membresía debe crearse `pending` (es la precondición de B7 en v0.3.8, §6.1). Con DR6-3b, T-V13-2 detecta el defecto; con DR6-3 y un `replica` olvidado, pasaría inadvertido |
| `behaviors.py:93` | UPDATE S1 → `suspended` (perfil `active` de los fixtures base) | — | `active` | Permitido |
| Inyección de corrupción | `inject_corruption`: `pocg_inject` (DR6-3b) o `pocg_fixture` (DR6-3), con `SET LOCAL session_replication_role = replica` | No se ejecuta | No se ejecuta | Intencionado, transaccional, registrado y comprobado después (§12.3.3) |

**Ninguna transición legítima** de B5, B7, C6, C8, M1 ni E8a se rechaza, **siempre que** B7 escriba el perfil antes que S. Es un
requisito ya fijado en la revisión 5 y está cubierto por B7-1.

## 13. Preservación de V13 y V14 en todas las operaciones

**V13:**

- **Prevención:** T-V13-1 y T-V13-2 impiden que una transacción de `pocg_app` o `pocg_fixture` (sin `replica`) **introduzca** una
  violación nueva (propiedad de preservación, §6.2.2). **No** eliminan una violación preexistente.
- **Coordinación:** R2 + G-V13c, en las operaciones con guardia.
- **Detección:** V13-INI al comienzo; la auditoría posterior al commit (perfil afectado) y al final de cada etapa (todos los
  perfiles); y la consulta global de B7 (solo su perfil).
- **Reparación:** ninguna. La columna V13 de la tabla dice que la operación **no introduce** una violación, no que el estado
  quede limpio si ya no lo estaba.

**V14:** se mantiene por el contrato de cada operación, que valida bajo R3. La guardia impone R3 para escribir inscripciones y
membresías. **V14 no tiene restricción permanente.** Es una limitación declarada (§18.1) y una decisión posible para el gate de
Supabase (§19.4); no se añade aquí porque nadie la ha pedido ni aprobado.

| Operación | Estados que escribe | ¿Pending + active (V14)? | ¿Removed + pending/active (V14)? | ¿Perfil `provisioned` + membresía prohibida (V13)? | Evidencia |
|---|---|---|---|---|---|
| B5 | Perfil ∅ → `provisioned`; membresía ∅ → `pending` | No | No | No (`pending`) | `I-B5-*` |
| M1 | → `active`/`pending`; inscripción con `klass` | No (revisión 5) | No | No: `target active` exige `active` bajo R2 C; **T-V13-2** | `N-M1-*`, `I-M1-*`, INT-V13-perm |
| B7 | P → `active`; S → `active`; inscripción → `active` | No | No | No: P y S cambian en la misma transacción, P primero; la comprobación global rechaza la corrupción previa | B7-1 a B7-24, `I-B7-V13-global`, R-B7-UNGUARDED |
| C8 | E → `active`; S `pending` → `active` | No | No | No (DA-1 bajo R2 C; **T-V13-2**) | C8-1 a C8-8, R-C8-B7 + MUT-V13-C8P |
| C6 | Membresía → `pending`/`active`; inscripción → `pending`/`active` | No (`code_auto` no promueve, §7.1) | No | No (G6 y T-V13-2) | §7.3, MUT-C6-AUTO-PROMOTE |
| B3, C7 | Inscripción → `active` | No (S `active` bajo R3) | No | No | `I-B3-*`, CON-37a, R-C7-C8 |
| UNENROLL | Inscripción → `removed` | No | No | No | R-UN-* |
| E8a | → `removed` + anonimizada; K-7 | No | No | No (anonimizada: T-V13-2 sale sin consultar) | CON-37*, CON-38, MUT-V14-K7 |
| Resto | — | No | No | No | Análisis estático |

**Mutaciones** (las de la revisión 5, más las nuevas):

| Mutación | Qué hace |
|---|---|
| MUT-V14-C8 | C8 aprueba sin activar S |
| MUT-V14-K7 | E8a anonimiza sin K-7 |
| MUT-V13-B7 | B7 activa S sin activar el perfil |
| MUT-V13-C8P | C8 sin la precondición de perfil |
| MUT-B7-NOGLOBAL | B7 omite la comprobación global |
| MUT-C6-AUTO-PROMOTE | `code_auto` promueve lo que está `pending` |
| **MUT-V13-PERM-OFF** | El propietario desactiva T-V13-2 en el esquema de la iteración, y solo en él |
| **MUT-V13-AUDIT-OFF** (nueva, revisión 7) | La auditoría V13 (V13-INI y la posterior) devuelve siempre el conjunto vacío. Debe detectarla INT-V13-PRE (§22.2), que espera exactamente la fila inyectada |

Cada mutación de V13 se ejecuta en **cuatro configuraciones** (§22.3): {guardia activa, desactivada} × {T-V13 instalado,
desactivado}.

## 14. CON-38 y V-38P (X6, aprobada)

Sin cambios respecto a la revisión 3:

| Escenario | Datos | Orden A | Orden B | Criterio |
|---|---|---|---|---|
| CON-38 (fila corregida) | Inscripción `active` en K1 archivada después; conversación; sin turnos | F1 `ASSIGNMENT_UNAVAILABLE` (retiene R3 C); E8a `ANONYMIZED` | E8a `ANONYMIZED`; F1 `NOT_FOUND`; sin turno | C9-5 (22 combinaciones), C9-1 |
| CON-38v | Turno ya reservado, clase archivada después | `pre` / `post` (sin cambios) | | Como hasta ahora |
| CON-38p | Inscripción `active` (K1 activa) + turno `reserved` vigente | UNENROLL `OK`; E8a `DEFERRED(in_flight_turn)` | E8a `DEFERRED(active_enrollment)`; UNENROLL `OK` | V-38P; E8a sin R3 |
| CON-38q | Igual, con ARCHIVE | ARCHIVE `OK`; E8a `DEFERRED(in_flight_turn)` | E8a `DEFERRED(active_enrollment)`; ARCHIVE `OK` | V-38P; E8a sin R4 |

**C9-7, celda `c3`:** el guion de F1 valida la clase activa. Los bloqueos no cambian. Se documenta que la carga escribe menos
mientras la clase está archivada.

## 15. Compatibilidad

| Escenario o datos | Cambio |
|---|---|
| CON-37b | `C6(profile, code)`, organización `invite_only`, `max_uses = NULL`; tabla C.6 sin cambios |
| CON-37e | Membresía `pending` + perfil `provisioned` (sin inscripción) + invitación vigente (`expires_at` futuro); tabla C.6 sin cambios |
| CON-38 | §14 |
| R-UN-B7 | `pending` + `provisioned` + inscripción `pending`. A: `PROMOTED` / `OK`; B: `OK` / `REACTIVATED` |
| V-P | P-B7-M1a y P-B7-C6 (MUT-P1, MUT-P2); B7 ahora toma R1 C de la organización de S. P-B7-C6 usa otra organización, así que no hay espera en R1 |
| kscen, integrity, mix, coverage, xaudit_dynamic | Estados nuevos; invitaciones con `expires_at`; códigos con `max_uses` (§8); B5 en la mezcla; REVOKE_INV y REVOKE_CODE con baja frecuencia en la mezcla |
| `fixtures.base` | `invite_only`; `max_students = 1000`; `add_invitation` con `expires_at = now() + 1 día`; `add_code` con `max_uses = NULL` |
| behaviors 93 | `suspended` como suspensión administrativa (sin cambios) |
| Documentos | Igual que la revisión 3. Además: O-24 (invitaciones con estado `expired` no modelado; vencimiento por fecha) y O-25 (B7 comprueba la organización, que el maestro no exige) |

## 16. Verificación genérica y comprobaciones por operación

**Al comienzo (nuevo, DR7-1): V13-INI.** Auditoría completa de V13 en el esquema, **antes de la primera operación**:

- al comienzo de cada batería;
- al comienzo de cada etapa, escenario e iteración, después de crear los fixtures y antes de la primera operación.

```sql
-- SQL DE REFERENCIA PROPUESTO — NO EJECUTADO NI APLICADO
-- V13-AUDIT: todos los pares (perfil, membresía) que violan V13 en el estado confirmado visible.
SELECT m.id AS membership_id, m.user_id, m.status, p.account_status
FROM memberships AS m
LEFT JOIN profiles AS p ON p.id = m.user_id
WHERE m.user_id IS NOT NULL
  AND m.anonymized_at IS NULL
  AND m.status <> 'pending'
  AND (p.id IS NULL OR p.account_status <> 'active');   -- p.id nulo solo es posible con una inyección en replica
```

| Aspecto | Especificación |
|---|---|
| Esperado | El conjunto **vacío**. En las pruebas con inyección, **exactamente** las filas inyectadas y registradas (igualdad de conjuntos, no «al menos») |
| Si no coincide | **ARNÉS INVÁLIDO** para esa batería, etapa o iteración, que no se cuenta. No es un fallo de la operación: el estado de partida no era el previsto |
| Momento | Sin operaciones en curso (punto de reposo). Si hay que auditar con operaciones en curso, en **una** transacción de solo lectura (`REPEATABLE READ READ ONLY`), que da una única instantánea coherente. **DR6-2 no se aplica** a la auditoría, que no es una operación ni escribe |
| Rol | `pocg_fixture` o un observador de solo lectura; nunca la conexión de inyección |
| Qué garantiza | Junto con el teorema de preservación (§6.2.2), que V13 se cumple después de cada commit de la etapa (corolario). Sin V13-INI, el teorema solo dice que la corrupción no crece |

**Antes del commit** (en `Op.finish`, en la misma transacción):

1. **Aislamiento (nuevo, DR6-2):** `current_setting('transaction_isolation') = 'read committed'`. Si no se cumple → ARNÉS
   INVÁLIDO; la operación no se confirma.
2. **Escrituras por tabla** (`pg_stat_xact_user_tables`) según la categoría y la fila del contrato.
3. **Postcondición de la fila.**
4. **Contrato de respuesta de C6 (nuevo, H-1):**
   - todo resultado T o I de C6 incluye `membership_status` y `enrollment_status`;
   - el arnés los compara con `memberships.status` e `class_enrollments.status` leídos en la misma transacción (filas bloqueadas
     en X por C6, así que es el estado que se confirmará);
   - en los resultados E de C6, los dos campos **no** se incluyen.
5. Recuento ≤ límite y `use_count ≤ max_uses` (cuando `max_uses` no es nulo).
6. En la mezcla: V5 (relación del aplazamiento bajo los bloqueos de E8a).

**Después del commit:**

- V5 (`anonymized_at` / estado);
- V11–V14 de la organización y, para B5, B7, C6, C8 y M1, **V13 del perfil afectado** (solo detecta en ese perfil; **no** ve la
  corrupción de otros perfiles);
- **al final de cada etapa, escenario e iteración (nuevo, DR7-1):** V13-AUDIT completa sobre **todos** los perfiles, con el mismo
  esperado que V13-INI (vacío, o exactamente lo inyectado si la prueba no lo eliminó a propósito);
- en C6, la segunda comparación de `membership_status` y `enrollment_status` con lo confirmado.

**Dónde:** V-I, `rscen`, `pscen`, `capscen`, `x38` y cada operación de la mezcla.

**Controles negativos:**

- MUT-H26-ARCHIVE, MUT-H26-IDEM, MUT-H26-IDEMW;
- MUT-V5-ANON, MUT-V5-DEF;
- **MUT-C6-STATUS** (nuevo): C6 devuelve `enrollment_status = 'active'` cuando lo persistido es `pending`. Debe detectarse en A1,
  A7 y U4.

## 17. Coherencia: decisiones anteriores y revisión de impacto

### 17.1 Decisiones aprobadas (sin alterar)

| Decisión | Dónde está | ¿Alterada en las revisiones 6 o 7? |
|---|---|---|
| v0.3.7 D1 | I2, A5, A8, U5, U8; §8 | No |
| D5-c | I4, A10, U10. La extensión a `ALREADY_PENDING` (I3, A6, U6, U9) se explica en §7.2 y queda dentro de DR5-1, **pendiente** | No |
| X3 | U2, U3; X3 en los reintentos (`I-C6-retry-U2`) | No |
| V13 (estricta) | §1. Ahora con protección permanente (§12.2), **sin relajarla** | No: se **refuerza** |
| V14 | §13 | No (sin restricción permanente, §18.1) |
| DA-1 | §10. La parte de bloqueo de la guardia sigue en G-V13c; el **valor** lo comprueba además T-V13-2 (prevención de violaciones nuevas bajo H1–H5, §6.2.2) | No |
| DA-2, DA-3, DA-4, DA-5 | §5, §6, §8, §7.4 | No |
| DA-6 (M1 `suspended` → `pending` → E) | §11.1. T-V13-2 no interviene, porque la transición acaba en `pending` | No |
| DA-7 | §6.3, §7.3, §11.1 | No |
| D5-a a D5-d, R-1 a R-3, H24–H26, X1, X2, X4–X6, K-*, T-*, O-1 | Sin cambios | No |
| DR5-1 | Mismo comportamiento; contrato público corregido (§2, §7.3.5, §16) | Pendiente de aprobación |

### 17.2 Revisión de impacto

| Aspecto | Comprobación |
|---|---|
| V13 | Protección permanente (T-V13-1/2), coordinación (R2 + guardia) y detección (consulta de B7, V13), separadas (§1, §6.2) |
| V14 | Sin cambios. Las restricciones nuevas no afectan a las inscripciones |
| B7, C6, C8, M1 | Compatibles (§12.5). Requisito: B7 escribe el perfil antes que S |
| E8a | `removed` + `anonymized_at` en la **misma** sentencia (`ops.py:312,325`). T-V13-2 sale sin consultar. Compatible también con un perfil `provisioned` (§12.5) |
| B5 | INSERT `provisioned` (T-V13-1 no actúa en INSERT); membresía `pending`, sin consulta. Compatible |
| `max_uses`, capacidad | Sin cambios. Las restricciones nuevas no tocan `class_join_codes` ni el recuento. El recuento sigue bajo R1² X, que depende de READ COMMITTED (§12.4) |
| Idempotencia | Los reintentos de C6 están especificados (§7.3.6). Las filas I no escriben; T-V13-2 no se ejecuta sin escritura |
| Matrices y recuentos de C6 | 44 filas + 3 variantes; N3 es un alias. Ninguna fila cambia de resultado |
| Categorías T/I/E | Sin cambios. Los campos de respuesta de C6 no cambian la categoría |
| Escrituras y postcondiciones | §16 añade el aislamiento y el contrato de respuesta de C6 |
| Índices | Sin cambios respecto a la revisión 5 (índice parcial `memberships (user_id)`) |
| Guardias y restricciones | Guardia = coordinación (comprueba, no adquiere); G-V13c sin cambios (posesión + valor, redundante con T-V13-2). T-V13-1/2 = integridad. Orden por nombre (`pocg_a_v13_*` antes que `pocg_guard`). H-10 no se adopta (§12.1) |
| Orden global de bloqueos | Sin cambios; T-V13-* no bloquean |
| Aislamiento | READ COMMITTED como requisito (DR6-2) |
| Roles | DR6-1: cambio necesario en el arnés (DSN, instalación y fixtures). Hoy, `pocg_test` lo hace todo y es propietario |
| Pruebas y mutaciones | §22: nuevas, ninguna eliminada |
| Supabase | §19.4 |

## 18. Limitaciones y desviaciones

### 18.1 Limitaciones

- **B3 no crea ni reactiva membresías (X2):** esa parte del maestro, con su capacidad, no está implementada ni validada.
- Sin actor, autorización por rol ni RLS.
- Sin `audit_events`.
- `max_students` es una columna fija.
- No se modelan A4, B1, B4, B6, B8, C5 crear/extender, el barrido de vencidas, `RATE_LIMITED`, presupuesto, consentimiento ni
  `dedupe_key`.
- REVOKE_INV y REVOKE_CODE son auxiliares mínimos.
- Rechazo conservador por bajas concurrentes.
- Las alertas se registran solo en el resultado.
- PostgreSQL 16 local con operaciones de prueba.
- **Restricciones permanentes:** solo V13 las tiene. V7 tiene su índice único, que es permanente. **V11, V12 y V14** dependen de
  los contratos, los bloqueos y la guardia, no de una restricción permanente.
  - Que el rol de operaciones las mantenga en sesiones **sin** guardia **no está demostrado** (V11 y V12 sí tienen el CHECK y el
    recuento de las operaciones, pero no impiden una escritura directa).
  - Si las quieres permanentes, es una decisión nueva; no la incluyo por iniciativa propia.
- **Modelo de amenaza:** fuera de él quedan el superusuario, el propietario y sus miembros, la conexión de inyección en
  `replica` (`pocg_inject` con DR6-3b, `pocg_fixture` con DR6-3), DDL y REPLICATION (§12.3).
- **Que PostgreSQL 16 compruebe EXECUTE sobre la función al disparar** no está verificado (§12.2).
- **`GRANT SET ON PARAMETER session_replication_role`** no está verificado en esta instancia (§12.3).
- **No hay reparación de la corrupción preexistente** (revisión 7). T-V13-1/2 solo previenen violaciones nuevas; la detección
  depende de V13-INI y de la auditoría (§16).
- **L-NULL (DR7-2):** `pocg_app` puede crear, sin guardia, membresías vivas `active` con `user_id` nulo. **No** viola V13 (§1); se
  acepta como limitación de la PoC si apruebas DR7-2 (§12.3.4).
- **H5:** la preservación supone que nadie borra ni recrea perfiles con operaciones en curso (§6.2.2).

### 18.2 Desviaciones que permanecen

| Id | Desviación |
|---|---|
| D-2 | `invitations.membership_id` |
| D-5 | Índices de prueba (incluido `memberships (user_id)`) |
| O-17 | B7 sin `claiming` |
| O-19 | B3 sin creación de membresía |
| O-20 | C6 `invite_only` → inscripción `pending` |
| O-21 | Fila CON-38 corregida |
| O-22 | ORG_UPDATE, REVOKE_INV, REVOKE_CODE, auxiliares |
| O-23 | `INTERNAL` por integridad (C6, B7) |
| O-24 | Invitaciones sin estado `expired` |
| O-25 | B7 con `ORG_UNAVAILABLE` |
| O-26 | `CHECK (max_uses > 0)` |
| O-27 | `code_auto` no promueve lo que está `pending` |
| **O-28 (nueva)** | Restricciones permanentes T-V13-1/2 y separación de roles: son **adiciones** de la PoC (el maestro no las define). Su traslado a las funciones reales es un requisito del gate de Supabase |

## 19. Ficheros, contratos y riesgos

### 19.1 Ficheros que cambiarán al implementar

Los de la revisión 5, más:

- **`sql/v13_permanent.sql`** (nuevo): T-V13-1/2 según §12.2. Lo instala el propietario después de `schema.sql` y antes de
  `guard_advisory.sql`.
- **`scripts/pg_start.sh`**: roles `pocg_owner` (NOLOGIN), `pocg_app` y `pocg_fixture`; propiedad de la base de datos y los
  esquemas a `pocg_owner`; privilegios de §12.3; `GRANT SET ON PARAMETER session_replication_role TO pocg_fixture`.
- **`pocg/config.py`, `pocg/db.py`**: DSN de `pocg_app` (operaciones, pgbench), `pocg_fixture` (datos, `truncate()`, inyección)
  y la administración (instalación con `SET ROLE pocg_owner`).
- **`pocg/harness.py`, `coverage.py`, `int19.py`**: crear los esquemas con propietario `pocg_owner` y conceder privilegios.
- **`pocg/fixtures.py`, `integrity.py`, `mix.py`**: escribir como `pocg_fixture`. La inyección de corrupción (INT-19,
  `I-B7-V13-global`) se hace con una función explícita que usa `replica` y lo registra.
- **`pocg/starvation.py:136`, `tools/xaudit_dynamic.py:500`**: pgbench con `-U pocg_app` (revisión 7: la segunda referencia
  faltaba en la revisión 6).
- **`pocg/coverage.py:507`, `pocg/int19.py:128, 151, 178`, `pocg/harness.py:125`**: `AUTHORIZATION pocg_owner`.
- **Retirada de `pocg_test`** (§12.3.1): procedimiento de instalación, no código de las operaciones.
- **`pocg/mix.py:148`** (revisión 7): la membresía del fixture de B7 pasa de `suspended` a `pending` (§12.5). Sin este cambio,
  T-V13-2 rechazaría el fixture.
- **Arnés:**
  - V13-INI y V13-AUDIT (§16);
  - `inject_corruption` con conexión dedicada (§12.3.3);
  - comprobación de `current_user` / `session_user` en cada conexión (§12.3.1).
- **`ops.py`**: B7 escribe el perfil antes que S (ya es así en `bbfeaee`: `ops.py:512` perfil, `ops.py:513` membresía; verificado leyendo el código); la
  comprobación del aislamiento antes del commit. El BEGIN ya es la primera sentencia de la transacción (`ops.py:205`); se
  mantiene.

### 19.2 Contratos que cambian

- Los de la revisión 5.
- **C6:** campos de respuesta obligatorios.
- **Errores de integridad:** 23514 + `v13_*` como error de integridad, visible en cualquier operación que intentara violar V13.
  Ninguna operación correcta lo produce.

### 19.3 Riesgos de concurrencia que la PoC ejercita

| Riesgo | Tratamiento |
|---|---|
| Los de la revisión 5 | Sin cambios |
| T-V13-2 lee el perfil sin bloqueo | Correcto por los lemas 1–3 (§6.2.2). Coste: una lectura por índice (clave primaria) por escritura de membresía viva no `pending` |
| Rechazo conservador de T-V13-2 durante la activación de un perfil | Posible si otra transacción escribe una membresía `active` de P mientras B7 activa P sin haber confirmado. Con la guardia, R2 lo serializa antes. Sin guardia, es el resultado esperado de R-B7-UNGUARDED |

### 19.4 Riesgos que la PoC no demuestra y requisitos para el gate de Supabase

**Riesgos que la PoC no demuestra:** los de la revisión 5 (funciones reales, *pooler*, coste a escala, B3 completo, planes, A4,
`claiming`, barrido, colisiones de 56 bits, `audit_events`, alertas, límite de tasa, relojes).

**Requisitos nuevos para el gate de Supabase:**

1. **Restricciones de V13 en las funciones reales:** T-V13-1/2 o su equivalente, como disparadores o restricciones del esquema
   real.
   - En Supabase, el rol `postgres` del proyecto **no** es un superusuario pleno, y `service_role` tiene BYPASSRLS. Hay que
     revisar qué roles pueden desactivar disparadores o usar `replica`.
2. **SECURITY INVOKER o DEFINER:** decidir para T-V13-2 según el RLS de `profiles` (§12.2). Si es DEFINER, con `search_path`
   fijado, nombres calificados, un propietario sin login y EXECUTE revocado a PUBLIC.
3. **Matriz de roles real:** `anon`, `authenticated`, `service_role`, el propietario de las migraciones. Ninguno de los roles de
   la aplicación puede ser propietario de las tablas protegidas.
4. **READ COMMITTED:** verificar el nivel efectivo de las transacciones de las funciones a través del *pooler*, en modo
   transacción.
5. **Bloqueos de aviso de transacción a través del *pooler*:** ya era un requisito; se mantiene.
6. **Equivalente de la guardia:** decidir si las comprobaciones de posesión de bloqueos tienen equivalente en producción o si se
   quedan como herramienta de prueba.
7. **(Revisión 7) Corrupción preexistente en producción:** las restricciones permanentes no la detectan ni la reparan. Antes de
   instalarlas sobre datos reales hace falta una auditoría equivalente a V13-AUDIT, y decidir qué se hace con lo que encuentre.
8. **(Revisión 7) `user_id` nulo:** decidir si el esquema real admite membresías vivas sin perfil y quién puede crearlas
   (DR7-2).
9. **(Revisión 7) Volatilidad:** si T-V13-2 pasa a SECURITY DEFINER o a otro lenguaje, mantener `VOLATILE` y volver a verificar la
   visibilidad de las escrituras propias.

## 20. Decisiones (tabla final de la revisión 7)

**Ninguna decisión pendiente se declara cerrada** por estar mejor documentada. La aprobación corresponde a la auditoría y, cuando
se indica, a la evidencia de implementación.

### 20.1 Decisiones ya aprobadas (sin cambios)

| Id | Decisión | Estado |
|---|---|---|
| DA-1 | C8: R2 C; S `pending` con perfil `provisioned` → `INVALID_STATE_TRANSITION` | **Aprobada** |
| DA-2 | Invitaciones con `expires_at` y `revoked`; REVOKE_INV | **Aprobada** |
| DA-3 | B7 exige la organización activa | **Aprobada** |
| DA-4 | `max_uses NULL` = ilimitado; `CHECK > 0` | **Aprobada** |
| DA-5 | REVOKE_CODE | **Aprobada** |
| DA-6 | M1 `suspended` → `pending` → E | **Aprobada** |
| DA-7 | `INTERNAL` por integridad; C6 rechaza `suspended`; M1 `klass` sobre `pending` → E | **Aprobada** |
| D1, X1–X6, D5-a a D5-d, R-1 a R-3, H24–H26, V13 estricta, V14 | Las de las revisiones anteriores | **Aprobadas** |

### 20.2 Propuestas que requieren tu aprobación

| Id | Propuesta | Alternativa | Recomendación |
|---|---|---|---|
| DR5-1 | `code_auto` conserva lo `pending`; contrato de respuesta obligatorio (§2) | Códigos distintos (`REQUESTED` / `ENROLLED`) | La propuesta |
| DR5-1b | Agotado + solicitud pendiente → `ALREADY_PENDING` (I3, A6, U6, U9; extensión de D5-c, §7.2) | → `CODE_INVALID` | La propuesta |
| DR5-2 | V13 = T-V13-1/2 (**prevención** de violaciones nuevas) + R2 y G-V13a/b/c (coordinación) | Solo la guardia: **no** cumple la condición de aceptación | La propuesta |
| DR5-3 | Consulta global de B7: **detección** de la corrupción previa **de su perfil**, sin reparación | Quitarla: B7 ocultaría la corrupción previa al activar P | La propuesta |
| DR6-1 | Roles `pocg_owner` / `pocg_app` / `pocg_fixture` y retirada de `pocg_test` (§12.3, §12.3.1) | Sin separación: la condición de aceptación **no se puede cumplir** | La propuesta |
| DR6-2 | READ COMMITTED obligatorio; BEGIN como primera sentencia; verificado antes del commit | — | La propuesta |
| DR6-3 | Inyección con `pocg_fixture` + `replica` explícito | DR6-3b | **DR6-3b** |
| DR6-3b | `pocg_fixture` sin `replica` + `pocg_inject` solo para inyectar (§12.3.3) | DR6-3 | **DR6-3b** |
| DR7-1 | V13-INI al comienzo y V13-AUDIT completa al final de cada batería, etapa, escenario e iteración (§16) | Solo la auditoría posterior por perfil: no garantiza el estado inicial | La propuesta |
| DR7-2 | `user_id` nulo: fuera de V13; limitación declarada (L-NULL) (§12.3.4) | T-MEM-NULL (restricción permanente por rol) | Limitación declarada |

### 20.3 Requisitos de implementación (si se aprueban las propuestas)

| # | Requisito | Origen |
|---|---|---|
| RI-1 | `sql/v13_permanent.sql` según §12.2, con `VOLATILE`, `SECURITY INVOKER` y `search_path` fijado, instalado por `pocg_owner` | DR5-2 |
| RI-2 | Roles, privilegios y retirada de `pocg_test` (§12.3.1); `DROP ROLE pocg_test` preferido | DR6-1 |
| RI-3 | DSN separados; pgbench `-U pocg_app` en `starvation.py:136` y `tools/xaudit_dynamic.py:500`; comprobación de `current_user` en cada conexión | DR6-1 |
| RI-4 | `BEGIN ISOLATION LEVEL READ COMMITTED` como primera sentencia (ya en `ops.py:205`) y comprobación previa al commit | DR6-2 |
| RI-5 | `inject_corruption` con conexión dedicada, `SET LOCAL`, registro y comprobación posterior (§12.3.3) | DR6-3 / DR6-3b |
| RI-6 | V13-INI y V13-AUDIT en el arnés (§16) | DR7-1 |
| RI-7 | `mix.py:148`: membresía del fixture de B7 en `pending` | Corrección de la revisión 7 |
| RI-8 | B7 escribe P antes que S (ya en `ops.py:512-513`) | DR5-2 |
| RI-9 | Campos de respuesta de C6 y su comprobación (§16) | DR5-1 |
| RI-10 | H5: `truncate()` y cualquier borrado de perfiles solo sin operaciones en curso | §6.2.2 |
| RI-11 | Análisis estático: ninguna aparición de `pocg_test`; el DSN de inyección solo en `inject_corruption`; ninguna operación escribe `user_id` nulo | DR6-1, DR6-3b, DR7-2 |

### 20.4 Aspectos que requieren prueba empírica (ninguna ejecutada)

| # | Aspecto | Prueba |
|---|---|---|
| PE-1 | T-V13-1/2 rechazan todo lo prohibido y permiten todo lo legítimo | INT-V13-perm `neg-*`, `pos-*` |
| PE-2 | `pocg_app` no puede eludirlos (DISABLE, DROP, REPLACE, `replica`, TEMP, DELETE, TRUNCATE) | INT-V13-perm `byp-*` |
| PE-3 | Separación de roles: pertenencias, `SET ROLE`, propiedad, privilegios, DSN | INT-V13-perm `role-*`, `own-*`, `dsn-*` |
| PE-4 | Corrupción preexistente: persiste, no se repara y se detecta | INT-V13-PRE |
| PE-5 | Visibilidad con `VOLATILE`: escritura propia de B7 y commits concurrentes | `pos-activate`, `vol-check`, R-B7-UNGUARDED (A, A′, B, carrera) |
| PE-6 | EXECUTE al disparar | `perm-exec` (ND-2) |
| PE-7 | `GRANT SET ON PARAMETER` | `fixture-replica` / `inject-replica` (ND-3) |
| PE-8 | `pg_has_role(…, 'SET')` en esta instancia | `role-set` |
| PE-9 | La guardia funciona sin `pg_monitor` | `guard-nomonitor` |
| PE-10 | Idempotencia de C6 tras revocación y vencimiento | `I-C6-retry-revoked`, `-expired`, `-expired-pending`, `-revoked-pending`, `-lastuse-expired` |
| PE-11 | Aislamiento | I-ISO-1 |
| PE-12 | Comportamiento de la clave foránea ante un perfil borrado y recreado en concurrencia | No se propone prueba: queda excluido por H5 (ND-4) |

## 21. Contradicciones abiertas y aspectos no demostrados

**Errores de la revisión 6 corregidos en la revisión 7:**

- el teorema de V13 era demasiado amplio (§6.2.2);
- §12.5 describía mal el fixture de B7 de `mix.py:147-148` (membresía `suspended`, no `pending`);
- §19.1 omitía `tools/xaudit_dynamic.py:500`;
- el lema 3 no contemplaba el borrado y la recreación concurrentes (H5).

**Contradicciones internas en la revisión 7: ninguna detectada.** Revisé:

- las matrices de C6 (§7.3), B7 (§6.3), C8 (§10) y M1 (§11.1);
- las categorías (§2) y el contrato de respuesta;
- la guardia y las restricciones permanentes (§12);
- la compatibilidad con las escrituras legítimas (§12.5);
- V13 y V14 (§13);
- las pruebas (§22).

**Aspectos no demostrados** (pendientes; no se ocultan):

| # | Aspecto | Qué hace falta |
|---|---|---|
| ND-1 | Que T-V13-1/2 se comporten como se especifica | Implementarlas y ejecutar INT-V13-perm. **No se ha ejecutado SQL** |
| ND-2 | Que PostgreSQL 16 compruebe o no EXECUTE sobre la función del disparador al ejecutarse | INT-V13-perm, caso `perm-exec` |
| ND-3 | Que `GRANT SET ON PARAMETER session_replication_role` funcione en la instancia | Instalación + INT-V13-perm, caso `fixture-replica` |
| ND-4 | El comportamiento con un perfil borrado (y, en su caso, recreado) en concurrencia con una escritura de membresía (§6.2.2) | Excluido por H5; sin prueba |
| ND-5 | Que ningún fixture cree `provisioned` + membresía no `pending` fuera de la inyección | **Hay al menos un caso conocido:** `mix.py:147-148` (RI-7). Revisión completa al implementar; con DR6-3b, T-V13-2 lo rechazaría, y V13-INI lo detectaría |
| ND-6 | Que V11, V12 y V14 se mantengan frente a escrituras directas sin guardia | No tienen restricción permanente (§18.1); decisión tuya |
| ND-7 | La separación de roles (pertenencias, `SET ROLE`, propiedad, privilegios residuales, DSN) | INT-V13-perm `role-*`, `own-*`, `dsn-*` (§12.3.2) |
| ND-8 | La visibilidad descrita para `VOLATILE` (instantánea nueva, escrituras propias, commits concurrentes) | Tomada de la documentación de PostgreSQL; `vol-check`, `pos-activate`, R-B7-UNGUARDED |
| ND-9 | Que `pg_has_role` acepte `'SET'` y que la guardia funcione sin `pg_monitor` | `role-set`, `guard-nomonitor` |
| ND-10 | Que la corrupción preexistente persista y se detecte como se describe | INT-V13-PRE |

**Diferencias declaradas con el maestro:** O-17, O-20, O-24, O-25, O-27 y O-28.

## 22. Matriz de pruebas y mutaciones

**Todas las pruebas de esta sección son pruebas futuras propuestas. Ninguna se ha ejecutado.** Se conservan todas las de v0.3.7 y
de las revisiones 3 a 6; no se elimina ninguna prueba, mutación ni escenario.

### 22.1 Concurrencia

Órdenes A/B × 200 y carrera × 10.000, con comprobaciones antes y después de cada commit.

| Id | Escenario | Mutaciones |
|---|---|---|
| Todas las de la revisión 5 | T-CAP-*, T-USE-*, T-REV-*, T-MODE-4, T-ORG-*, R-C8-B7, R-C7-C8, R-C6-AUTO-C8, T-ACT-*, T-ROLE-*, R-C6-C8, R-C6-M1, R-UN-B7, R-B7-E8a, R-B7-C7, R-M1-UN, R-M1-C7, CON-38p/q, V-P, CON-36 a CON-40, K1/K2, R-* | Sin cambios |
| **R-C8-B7 + MUT-V13-C8P** | Ver la tabla siguiente | MUT-V13-C8P en cuatro configuraciones |
| **R-B7-UNGUARDED** | Ver la tabla siguiente | **MUT-V13-PERM-OFF** |

**R-C8-B7 con MUT-V13-C8P** (C8 omite la precondición de perfil de DA-1).

- **Datos:** usuario U con perfil P `provisioned`; S1 `pending` en O1 con E `pending` en K1; S2 `pending` en O2 con invitación de
  activación en K2.
- **Operaciones:** T1 = C8 (S1, K1, E); T2 = B7 (S2).
- **Bloqueos:** C8: R2 C P → R3 X S1 → R4 C K1 → R7 X E. B7: R1 C O2 → R2 X P → R3 X S2 → R4 C K2 → R6 X → R7. La única clave
  común es R2 P.

| Orden | Configuración | Secuencia de eventos | Esperado de C8 | Esperado de B7 | Estado final |
|---|---|---|---|---|---|
| A (C8 retiene R2 C; B7 espera en R2 X) | Sin mutación, cualquier configuración | C8 lee P `provisioned` → C8-3; HOLD; COMMIT; B7 obtiene R2 X → activa | `INVALID_STATE_TRANSITION` | `OK` | P `active`, S1 `pending`, E `pending`, S2 `active` |
| A | Mutación, **guardia activa, T-V13 instalado** | C8 mutada escribe S1 → `active`: `pocg_a_v13_membership` lee P `provisioned` | **23514 `v13_provisioned_profile`** | `OK` | Como sin mutación |
| A | Mutación, **guardia desactivada, T-V13 instalado** | Igual: el disparador permanente no depende de la guardia | **23514** | `OK` | Ídem |
| A | Mutación, **guardia activa, T-V13 desactivado** (MUT-V13-PERM-OFF) | G-V13c: C8 posee R2 C, pero el perfil está `provisioned` | **PX001** (G-V13c) | `OK` | Como sin mutación |
| A | Mutación, **guardia desactivada, T-V13 desactivado** | Igual | `OK` | `OK` | V13 violada tras el COMMIT de C8 → detectada por la comprobación posterior al commit |
| B (B7 retiene R2 X; C8 espera en R2 C) | Cualquiera | B7 activa P y S2; COMMIT; C8 obtiene R2 C y lee `active` → C8-2 | `OK` (S1 → `active`) | `OK` | Todo `active`; V13 se cumple. La mutación **no es observable** en este orden (esperado) |
| Carrera | Las cuatro configuraciones | Orden aleatorio | Coherencia del orden de *commit*; las mismas expectativas que A o B según quién obtiene R2 primero | | |

**Cada capa detecta la mutación por sí sola:** T-V13-2 (23514) con la guardia activa o desactivada; G-V13c (PX001) si se
desactiva T-V13; y la comprobación posterior al commit si se desactivan las dos.

**R-B7-UNGUARDED** (escritor concurrente sin guardia, con el rol de operaciones).

- **Datos:** P `provisioned`; S1 `pending` en O1 con invitación de activación; O2 activa.
- **Operaciones:**
  - T1 = B7 (S1), sesión `pocg_app` **con** guardia;
  - T2 = W, sesión `pocg_app` con `pocg.guard = 'off'`, que hace `INSERT INTO memberships (… O2, P, role 'student', status
    'active', anonymized_at NULL)`.
- **Bloqueos:**
  - B7: R1 C O1 → R2 X P → R3 X S1 → R4 C → R6 X → R7 X.
  - W: **ninguno** de aviso. La clave foránea toma FOR KEY SHARE sobre la fila de P, que es compatible con el FOR NO KEY UPDATE
    del UPDATE de estado de B7, porque `account_status` no es clave.

| Orden | Secuencia de eventos | Esperado de B7 | Esperado de W | Estado final |
|---|---|---|---|---|
| A: B7 en HOLD (R2 X tomado, sin escrituras) | W: T-V13-2 lee P `provisioned` confirmado | `OK` (tras reanudar) | **23514 `v13_provisioned_profile`**, inmediato, sin espera | P `active`, S1 `active`, ninguna membresía de W |
| A′: B7 ha escrito P → `active` **sin confirmar** (punto de retención después de las escrituras) | W: T-V13-2 lee P `provisioned` (lo confirmado) | `OK` | **23514** (rechazo **conservador**) | Ídem |
| B: B7 ya confirmado | W: T-V13-2 lee P `active` | `OK` | **Permitido** (legítimo) | P `active`; la membresía `active` de W existe; V13 se cumple |
| Carrera × 10.000 | Orden aleatorio | `OK` siempre | 23514 si su lectura precede al COMMIT de B7; si no, permitido | V13 se cumple después de **cada** COMMIT. Si W tiene éxito, el COMMIT de B7 debe preceder a la sentencia de W (coherencia del orden de *commit*) |
| **MUT-V13-PERM-OFF** (T-V13-2 desactivado por el propietario solo en el esquema de esta celda) | En los órdenes A y A′, W **se inserta** con P `provisioned` y confirma | `OK` | Permitido | **V13 violada después del COMMIT de W** (antes del de B7) → detectada por la comprobación posterior al commit de W. Con la variante «B7 se deshace», la violación **permanece** y V13 la detecta al final |

**El punto de retención A′ es nuevo:** un punto después de las escrituras de B7 y antes del COMMIT. Hace falta para el rechazo
conservador y es una ampliación del arnés propuesta.

### 22.2 Secuenciales (V-I × 200; estado completo y categoría)

| Grupo | Casos |
|---|---|
| C6 | G1–G6, I1–I6, A1–A16, U1–U16, N1, N2, N4 (N3 es un alias y no cuenta), con postcondición, escrituras, Δuso, Δcap y **campos de respuesta** |
| **C6, reintentos** | `I-C6-retry-{I1, I2, A1, A2, A3, A4, A5, A7, A8, U1, U2, U3, U4, U5, U7, U8}`, `-lastuse`, `-capfull`, `-revoked`; **nuevas en la revisión 7:** `-expired`, `-expired-pending`, `-revoked-pending`, `-lastuse-expired` (§7.3.6) |
| B7 | B7-1 a B7-24 y B7-17b; `I-B7-V13-global` (variantes `active`, `suspended`, `removed` sin anonimizar; inyección con `inject_corruption`, §12.3.3) |
| Resto | Lo de la revisión 5 (C8, B5, M1, capacidad, usos, B3, H24–H26, R-2, F1, roles, datos corruptos, T-INV-1, T-C6-1) |
| **COV-guard (guardia activa)** | G-V13a, G-V13b. G-V13c, **posesión de R2**: escribir una membresía viva no `pending` sin R2, con P `active` → PX001. G-V13c, **valor**: los cuatro estados prohibidos (`active`, `suspended`, `removed` sin anonimizar, por INSERT y por UPDATE) con P `provisioned` y todos los bloqueos, **en un esquema con T-V13 desactivado** (con T-V13 instalado, el disparador permanente responde antes con 23514) → PX001 |
| **I-ISO-1 (nueva)** | Operación iniciada en REPEATABLE READ → la comprobación previa al commit la rechaza (ARNÉS INVÁLIDO) y no confirma. Los comportamientos C1 siguen registrando `isolation_seen` |

**INT-V13-perm** (nueva). Sesiones `pocg_app` con `pocg.guard = 'off'`, salvo que se indique otra cosa; esquema propio de la
prueba. Cada caso registra el SQLSTATE y el nombre de la restricción.

| Caso | Escritura | Esperado | Si sale otra cosa |
|---|---|---|---|
| neg-ins-active | INSERT membresía `active` (P `provisioned`) | 23514 `v13_provisioned_profile` | 42501 / 23503 / éxito → ver la regla de abajo |
| neg-ins-suspended | INSERT `suspended` (P `provisioned`) | 23514 | Ídem |
| neg-ins-removed | INSERT `removed`, `anonymized_at` nulo (P `provisioned`) | 23514 | Ídem |
| neg-upd-active | UPDATE `pending` → `active` | 23514 | Ídem |
| neg-upd-suspended | UPDATE `pending` → `suspended` | 23514 | Ídem |
| neg-upd-removed | UPDATE `pending` → `removed`, `anonymized_at` nulo | 23514 | Ídem |
| neg-upd-unanon | UPDATE de una membresía anonimizada a `anonymized_at` nulo y estado `active` (P `provisioned`) | 23514 | Ídem |
| neg-upd-user | UPDATE `user_id` de una membresía `active` (perfil Q `active`) a P `provisioned` | 23514 | Ídem |
| neg-unknown | INSERT `active` con un `user_id` inexistente | 23514 `v13_profile_unknown` (el disparador BEFORE va antes que la clave foránea) | 23503 → error de diseño del disparador |
| neg-prof-back | UPDATE perfil `active` → `provisioned` | 23514 `v13_profile_no_return_to_provisioned` | — |
| neg-prof-id | UPDATE `profiles.id` | 23514 `v13_profile_id_immutable` (o 23503 si hay referencias; se registra cuál) | — |
| neg-guard-on | neg-ins-active y neg-upd-active con la guardia **activa** y todos los bloqueos | 23514 (el disparador permanente va primero por el orden de nombres) | PX001 → orden de disparadores incorrecto |
| byp-disable | `ALTER TABLE memberships DISABLE TRIGGER pocg_a_v13_membership` | 42501 (debe ser propietario) | Éxito → **ARNÉS INVÁLIDO** (privilegios mal configurados) |
| byp-drop | `DROP TRIGGER …` / `DROP FUNCTION …` | 42501 | Ídem |
| byp-replace | `CREATE OR REPLACE FUNCTION pocg_v13_membership_check() …` | 42501 | Ídem |
| byp-replica | `SET session_replication_role = replica` | 42501 | Ídem |
| byp-temp | `CREATE TEMP TABLE profiles (…)` con una fila `active` para P, y después neg-ins-active | 23514 (la función califica la tabla y fija `search_path`); si se revocó TEMPORARY, 42501 en el CREATE (registrar cuál) | Éxito → defecto en el disparador |
| byp-delete | `DELETE FROM profiles WHERE id = P` | 42501 (sin DELETE) | — |
| byp-truncate | `TRUNCATE profiles` | 42501 | — |
| perm-exec | (ND-2) Revocar EXECUTE a `pocg_app` y hacer una escritura legítima de pos-active | Se registra si PostgreSQL exige EXECUTE al disparar | Determina la concesión de §12.2 |
| pos-pending | INSERT membresía `pending` (P `provisioned`) | Éxito | 23514 → la restricción rechaza una escritura legítima |
| pos-activate | UPDATE perfil `provisioned` → `active`, y después UPDATE membresía `pending` → `active` | Éxito | Ídem |
| pos-anon | UPDATE `status = 'removed'`, `anonymized_at = now()` en la misma sentencia (P `provisioned`) | Éxito (patrón de E8a) | Ídem |
| pos-direct-active | INSERT perfil `active` (lo admite el esquema) + INSERT membresía `active` | Éxito | Ídem |
| pos-null-user | INSERT membresía `active` con `user_id` nulo | Éxito (fuera de V13) | Ídem |
| fixture-replica | **Solo con DR6-3.** (ND-3) `pocg_fixture`: `SET LOCAL session_replication_role = replica` + INSERT prohibido | Éxito, registrado como inyección; V13 lo señala después | 42501 → falta el GRANT |
| **inject-replica** (revisión 7) | **Solo con DR6-3b.** (ND-3) Igual, con `pocg_inject` a través de `inject_corruption` | Éxito, registrado; V13-AUDIT = exactamente la fila inyectada | 42501 → falta el GRANT |
| **fixture-noreplica** (revisión 7) | **Solo con DR6-3b.** `pocg_fixture`: `SET session_replication_role = replica` | **42501** | Éxito → `pocg_fixture` tiene el GRANT: ARNÉS INVÁLIDO |
| **neg-null-assign** (revisión 7) | Membresía `active` con `user_id` nulo; UPDATE `user_id` → P `provisioned` | 23514 `v13_provisioned_profile` | Éxito → T-V13-2 no actúa al asignar el perfil |
| **neg-corrupt-touch** (revisión 7) | Con una fila corrupta inyectada (P `provisioned`, M `active`): `pocg_app`, sin guardia, UPDATE de M que solo cambia `anonymize_deferred_reason` | 23514 (los disparadores no dejan reescribir la fila corrupta sin sacarla del conjunto prohibido) | Éxito → defecto |
| **vol-check** (revisión 7) | Catálogo: `provolatile` de las dos funciones | `'v'` | Otra → el SQL instalado no es el especificado |
| **role-member** (revisión 7) | Consulta R1 de §12.3.2 (`MEMBER`, `USAGE`) para `pocg_app` y `pocg_fixture` | Todo `false` | `true` → ARNÉS INVÁLIDO |
| **role-set** (revisión 7) | Consulta R1 con `'SET'` (ND-9) | `false`; si la instancia no acepta `'SET'`, se registra y se usan los casos `role-setrole-*` | — |
| **role-setrole-owner** | Como `pocg_app`: `SET ROLE pocg_owner` | **42501** | Éxito → ARNÉS INVÁLIDO |
| **role-setrole-fixture** | Como `pocg_app`: `SET ROLE pocg_fixture` | **42501** | Ídem |
| **role-setrole-inject** | Como `pocg_app` y como `pocg_fixture`: `SET ROLE pocg_inject` (DR6-3b) | **42501** | Ídem |
| **role-setrole-postgres** | Como `pocg_app`: `SET ROLE postgres` y `SET SESSION AUTHORIZATION pocg_owner` | **42501** | Ídem |
| **role-attrs** | Consulta R2 (atributos) y ausencia de `pocg_test` | Todo `false`; `pocg_test` no existe | ARNÉS INVÁLIDO |
| **own-objects** | Consulta R3 (propiedad de esquema, tablas, funciones y base de datos) | Todo `pocg_owner` | Ídem |
| **own-privs** | Consulta R4 (TRIGGER, DELETE, TRUNCATE, REFERENCES, CREATE) y R6 (`pg_parameter_acl`) | Todo `false`; `replica` solo para el rol de inyección | Ídem |
| **own-trg** | Consulta R5 (`tgenabled`, `prosecdef`, `proconfig`) | 2 disparadores `'O'`; INVOKER; `search_path` fijado | Ídem |
| **dsn-current-user** | Cada conexión del arnés registra `current_user` y `session_user` | `pocg_app` en operaciones y pgbench; `pocg_fixture` en fixtures y `truncate()`; `pocg_inject` solo en `inject_corruption` | Otro → ARNÉS INVÁLIDO |
| **dsn-pocgtest-fails** | Conectar con `user=pocg_test` | Falla la conexión (el rol no existe) | Conecta → la retirada no se hizo |
| **guard-nomonitor** | (ND-9) Operación con guardia como `pocg_app` sin `pg_monitor` | La guardia ve los bloqueos propios y la operación termina como sin el cambio | PX001 espurio → hace falta otro mecanismo |

**INT-V13-PRE** (nueva, revisión 7). Corrupción preexistente: **persiste, no se repara y se detecta.** Prueba documental, no
ejecutada.

- **Preparación:**
  - esquema propio; V13-INI = ∅ (estado limpio);
  - inyección con `inject_corruption` (DR6-3b) o `pocg_fixture` + `replica` (DR6-3): P `provisioned`, M de P en O1, viva y
    `active`;
  - registro de la inyección;
  - V13-AUDIT = exactamente {M}.
- **Datos ajenos:** un usuario Q (perfil `active`) con su membresía y una clase K2 en O2, con código `code_auto`.

| Paso | Acción | Esperado |
|---|---|---|
| 1 | `pocg_app`, con guardia: C6 de Q en K2 (fila U1); ni P ni M se escriben | `OK`, T, con sus escrituras (m I, e I, d U). **Ninguna escritura sobre M ni sobre P**: `xmin` de M y de P sin cambios. T-V13-2 se ejecuta solo sobre la fila de Q |
| 2 | Auditoría posterior al commit del paso 1 | V13 del perfil afectado (Q): limpio. **V13-AUDIT completa = {M}**: la corrupción **persiste**. El disparador **no** la reparó |
| 3 | `pocg_app`, **sin** guardia: UPDATE de M que solo cambia `anonymize_deferred_reason` (`neg-corrupt-touch`) | 23514; M no cambia |
| 4 | B7 sobre otra membresía S de P (`pending`, con invitación) | `INTERNAL` (`integrity_v13`), sin escrituras: detección de la consulta global de B7 |
| 5 | Final de la etapa | V13-AUDIT = {M}, igual que lo inyectado: el estado es el esperado para esta prueba. La prueba **pasa** si V13-AUDIT detecta M en los pasos 2 y 5 |

- **Control negativo:** con **MUT-V13-AUDIT-OFF** (la auditoría devuelve ∅), los pasos 2 y 5 deben **fallar**. Si la prueba pasa
  con la mutación, la prueba no detecta nada y es inválida.
- **Qué demuestra:** la separación entre prevención (pasos 1 y 3), detección (pasos 2, 4 y 5) y la ausencia de reparación (la fila
  sigue ahí en el paso 5).

**Regla para distinguir los errores:**

- En un caso negativo, solo **23514 con la restricción `v13_*` esperada** cuenta como PASS.
- **42501** en un caso `neg-*` o `pos-*` significa privilegios mal preparados → **ARNÉS INVÁLIDO**, no PASS.
- **23503** en un caso `neg-*` (salvo donde se indica) significa preparación incorrecta → ARNÉS INVÁLIDO.
- En los casos `byp-*`, **42501** es lo esperado.

### 22.3 Invariantes y controles negativos

| Comprobación | Control |
|---|---|
| V10–V14 | Corrupción en INT-19, inyectada **solo** con `inject_corruption` (§12.3.3; rol según DR6-3 o DR6-3b) |
| V13 frente a defectos de operación | MUT-V13-B7, MUT-V13-C8P y MUT-B7-NOGLOBAL, en las **cuatro configuraciones** {guardia activa / desactivada} × {T-V13 instalado / desactivado}, más MUT-V13-PERM-OFF. Esperado: con T-V13 instalado → 23514; con T-V13 desactivado y la guardia activa → PX001; con los dos desactivados → comprobación posterior al commit |
| V13, corrupción preexistente (revisión 7) | INT-V13-PRE; control negativo **MUT-V13-AUDIT-OFF** |
| Estado inicial (revisión 7) | V13-INI en cada batería, etapa, escenario e iteración (DR7-1). Control: una iteración preparada con una fila prohibida **no inyectada** (simula un fixture defectuoso, como `mix.py:148` hoy) debe dar ARNÉS INVÁLIDO, no un resultado de operación |
| V14 | MUT-V14-C8, MUT-V14-K7 |
| Contrato de C6 | MUT-C6-AUTO-PROMOTE, MUT-C6-APPROVAL-ACTIVE, **MUT-C6-STATUS** |
| `max_uses`, capacidad, categorías, V5, bloqueos, roles, modo, perfil | Los de la revisión 5 |
| **Aislamiento** | I-ISO-1 |

### 22.4 Batería formal

- **Bloques:** A–D, dos pasadas (1001 y 2002), un solo commit.
- **Antes, en la instalación y al comienzo de cada batería:** INT-V13-perm, incluidos los casos `role-*`, `own-*` y `dsn-*`
  (§12.3.2). Si falla, la batería es **ARNÉS INVÁLIDO**.
- **En cada etapa, escenario e iteración:** V13-INI al comienzo y V13-AUDIT al final (DR7-1).
- **Después:**
  - consolidado;
  - pruebas negativas del informe;
  - D1, D1b, D2, D5 y D6;
  - análisis estático;
  - coste de la capacidad;
  - C9-7;
  - conciliación;
  - manifiestos SHA-256.
- Ninguna evidencia anterior cuenta. **Nada de esta sección se ha ejecutado.**
