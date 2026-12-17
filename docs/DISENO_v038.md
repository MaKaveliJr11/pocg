# PoC-G v0.3.8: diseño previo a la implementación

- **Base:** commit `d8e8550`, con el árbol limpio. Todavía no se ha modificado código.
- **Fuentes:** maestro v0.3 (revisión 12), v0.2 y parches v0.3.1–v0.3.4, en su versión vigente.
- **Alcance:** PostgreSQL local. No incluye Supabase ni producción.

**Antes de cambiar contratos** hay que resolver las contradicciones del §0, como pediste («preséntala antes de cambiar el
contrato»). El resto del diseño indica qué cambia según cada respuesta.

## 0. Contradicciones que necesito que resuelvas antes de implementar

| # | Contradicción | Opciones | Recomendación |
|---|---|---|---|
| **X1** | **Estados de la activación pendiente (D-4).** El maestro B5 crea perfil `provisioned` + membresía **`pending`**. La PoC (D-4, documentada desde v0.3.4) usa perfil `pending` + membresía **`suspended`**. Con D5-a (cuentan `active` + `pending`), una membresía aprovisionada en `suspended` **no contaría**, y B7 se convertiría en una ruta que aumenta el recuento sin que el maestro lo prevea. `code_with_approval` también exige el estado de membresía `pending`, que el esquema de la PoC no tiene | **(a)** Alinear con el maestro: membresía `pending` y perfil `provisioned` (renombra el `pending` del perfil). B5 deja la membresía en `pending`; B7 hace `pending` → `active` (no aumenta el recuento); M1 acepta `target_status` ∈ {`active`, `pending`}; `suspended` queda solo como suspensión administrativa (A4), que no cuenta. **(b)** Mantener D-4 y contar también las `suspended` aprovisionadas, lo que confunde suspensión y aprovisionamiento | **(a).** Es lo que dice el maestro y evita una regla de recuento ad hoc. Cambia el contrato de M1 (`target_status`) y los datos de B7, V-P, kscen e integrity; los criterios no cambian |
| **X2** | **B3 crea o reactiva la membresía** (maestro: «crea o reactiva la membresía (`active`)»; capacidad de plan). La PoC modela B3 solo como la parte de inscripción, con una membresía de estudiante ya activa. Si B3 creara membresías, CON-37b (B3 frente a E8a, tabla C.6) cambiaría de contrato: tras anonimizar, B3 crearía una membresía nueva en lugar de devolver `INVITATION_INVALID` | **(a)** Mantener el modelo de la PoC y documentarlo. La creación de membresías por invitación se ejerce con el núcleo M1 (B5 y pruebas de M1). La capacidad de B3 no puede fallar (no añade membresías). **(b)** Implementar B3 completo (invitación por correo, rol, M1 interno) y redefinir CON-37b | **(a).** (b) modificaría un contrato de C.6/C.9, que no se pueden cambiar. Queda como limitación explícita |
| **X3** | **Reingreso con `code_auto`.** El maestro: «un estudiante retirado que vuelve a canjear queda en `pending` aunque sea `code_auto`» [RECOMENDACIÓN; PENDIENTE]. D1 (v0.3.7) lo aplicó a la **inscripción** retirada, pero no dice qué pasa si lo retirado es la **membresía** | **(a)** Membresía retirada + `code_auto` → membresía `pending` + inscripción `pending` (consume capacidad: `pending` cuenta). **(b)** Membresía `active` + inscripción `pending` | **(a).** «Queda en pending» se aplica a las dos |
| **X4** | **Inscripción en una clase archivada (D-5-d).** Pides documentar que no da acceso a actividades ni al chat. El maestro F1 lo exige («la actividad y la clase no están archivadas»). Pero la PoC (D-3, **aprobada** en v0.3.5 para aislar P2 en CON-38) deja que F1 abra un turno con la clase archivada | **(a)** Mantener D-3 (solo es un dato de prueba de CON-38) y documentar que la función real debe rechazar una clase archivada. **(b)** Hacer que F1 exija la clase activa y rehacer los datos de CON-38 (P2 solo sería alcanzable por CON-38v) | **(a).** (b) cambia los datos aprobados de un escenario de C.9. La limitación queda escrita en el catálogo y en el informe |
| **X5** | **Resultados de H26 y de R-3** donde el maestro no da un código exacto | C4 al mismo titular → `ALREADY_ASSIGNED` (éxito idempotente, sin transición). ARCHIVE y C3 sobre una clase ya en el estado pedido → `INVALID_STATE_TRANSITION` (maestro C3). Titular distinto → `FORBIDDEN` (código del maestro). Clase inexistente o ajena → `NOT_FOUND`. TURN_END sobre un turno ya `committed` → `ALREADY_COMMITTED` (idempotente) y sobre uno `expired` → `TURN_EXPIRED` (el cliente ve `TURN_FAILED`) | Las de la izquierda |

**Ninguna de estas respuestas cambia los criterios C.9.** X1 y X4 cambian datos o contratos de prueba que hay que documentar como
desviaciones.

## 1. Matriz de decisiones incorporadas

| Decisión | Qué se implementa | Dónde |
|---|---|---|
| D5-a | Recuento = membresías `role = student` con `status` ∈ {`active`, `pending`} y `anonymized_at IS NULL`. **Estado de la membresía ≠ estado del perfil:** el perfil (`provisioned`/`active`) no cuenta. Solo las transiciones que **meten** una membresía en el conjunto contado consumen capacidad. Los resultados idempotentes nunca fallan por capacidad | `M1` (núcleo), `C6` (modos), guardia, V11 |
| D5-b | Límite nulo (`organizations.max_students IS NULL`) al **aumentar** el recuento → `INTERNAL` (detalle `entitlement_not_configured`). Se registra una alerta en el resultado. Una operación que no aumenta el recuento no consulta el límite | `M1`, `C6` |
| D5-c | Orden de C6: (1) autenticidad (el código existe, es de K, K es de la organización, activo, no revocado, vigente); (2) autorización según el modo; (3) idempotencia (`ALREADY_ENROLLED` / `ALREADY_PENDING`, **antes** de mirar `max_uses`); (4) `max_uses`; (5) capacidad; (6) escritura. Un código revocado, ajeno, vencido o inexistente nunca llega a (3). El contador no cambia en (3) | `C6` |
| D5-d | B3 con clase archivada → `INVITATION_INVALID`, sin consumir la invitación. B7 activa e inscribe aunque la clase esté archivada (el maestro B7 no exige clase activa). Lo del acceso al chat depende de **X4** | `B3`, `B7`, catálogo |
| R-1 (a) | Unicidad `(organization_id, user_id, role)` entre las membresías vivas. Ranura R3 sub 0 = (org, usuario, **rol**). V7 por rol. Desaparece `ROLE_MISMATCH` (M1 con otro rol crea su propia membresía). E8a ya trabaja por membresía: anonimizar la de estudiante no toca la de profesor | esquema, `M1`, guardia, V7, SPEC |
| R-2 | C8 devuelve `INVALID_STATE_TRANSITION` cuando la inscripción no está `pending` (antes `ENROLLMENT_INVALID`). C8, al aprobar, **activa también la membresía `pending`** (maestro C8) | `C8` |
| R-3 | M1 pasa a ser **interno**. Las operaciones públicas B5 (nueva, una envoltura fina de M1), B3, B7 y C6 traducen sus códigos según la tabla del §4.2. TURN_END devuelve el contrato de F5 (X5). Las pruebas que ejercen M1 directamente se declaran «pruebas del núcleo interno» | `ops.py`, mezcla |
| H24 | C7: la organización se compara **antes** que el estado; inexistente o ajena → `NOT_FOUND`; archivada de la propia organización → `CLASS_ARCHIVED` (maestro §9) | `C7` |
| H25 | C1 y C4 exigen que el profesor sea de la organización de la clase; si no, `TEACHER_INVALID` (uniforme: no distingue ajeno de inexistente). **V10**: `classes.teacher_membership_id` de otra organización | `C1`, `C4`, V10, INT-19 |
| H26 | Ningún `OK` sin transición: §4.2 y X5. Comprobación genérica «éxito ⇒ postcondición» en V-I y en la mezcla | `C3`, `C4`, `ARCHIVE`, `TURN_END`, arnés |
| V5 en la mezcla | Ganchos `pre_commit_check` (en la transacción de E8a, con sus bloqueos aún retenidos: relación del aplazamiento) y `post_commit_check` (`anonymized_at` y estado) | `Op.finish`, `mix.py` |
| Cobertura B7/M1 | Pruebas de los §5.1 y §5.3, todas con el estado final de cada entidad afectada | `integrity`, `rscen` |
| V-P | Se integra en la batería (`pscen` en el guion A/C) | `scripts/v038.sh` |

## 2. Cambios al modelo de membresías por rol (R-1)

| Elemento | Antes (v0.3.6–v0.3.7) | v0.3.8 |
|---|---|---|
| Índice único parcial | `(organization_id, user_id) WHERE anonymized_at IS NULL AND user_id IS NOT NULL` | `(organization_id, user_id, role)` con el mismo predicado |
| Ranura | `pocg_akey_slot(org, usuario)`, R3 sub 0 | `pocg_akey_slot(org, usuario, rol)`, R3 sub 0; el hash incluye el rol |
| V7 | Como mucho una viva por (org, usuario) | Como mucho una viva por (org, usuario, rol) |
| M1 | Descubre la viva del par y devuelve `ROLE_MISMATCH` si el rol difiere | Descubre la viva de **(org, usuario, rol)**. El rol ya no puede diferir: desaparece `ROLE_MISMATCH` |
| Guardia | INSERT en `memberships` exige la ranura (org, usuario) | Exige la ranura (org, usuario, rol) |
| E8a | Por membresía | Sin cambios, y se prueba que no altera la otra membresía del usuario |
| B7 | Activa el perfil y la membresía S | Igual; **no toca** otras membresías del mismo usuario (por ejemplo, una de profesor `pending` en otra organización) |
| Consultas que suponían una sola membresía | La ranura de M1, el descubrimiento de M1, V7 y las recetas de la auditoría dinámica (D1b) | Todas pasan a buscar por rol. El resto de las consultas ya usan el id de membresía |

**Pruebas de coexistencia** (V-I, más V-R para la concurrencia):

- dos roles del mismo usuario en la misma organización (profesor + estudiante);
- reactivar o retirar uno no cambia el otro;
- E8a de la membresía de estudiante deja intacta la de profesor y sus clases;
- dos M1 concurrentes del mismo usuario con **roles distintos** no se esperan en la ranura (claves distintas) y crean dos filas;
- con el **mismo** rol, se serializan y solo hay una fila;
- mutación «ranura sin rol», que rompe la coexistencia;
- mutaciones `MUT-K2_sin_ranura` y `MUT-K2_reactiva_anonimizada`, que deben seguir detectándose.

## 3. Nuevo protocolo de capacidad

### 3.1 Rutas que cambian el recuento (D5-a; según X1-a)

| Ruta | Efecto sobre el recuento | ¿Toma la clave de capacidad? |
|---|---|---|
| M1 / B5: crear una membresía de estudiante `active` o `pending` | **+1** | Sí (siempre que `role = student`) |
| M1: reactivar una de estudiante desde `removed` o `suspended` hacia `active` o `pending` | **+1** | Sí |
| C6 `code_with_approval` / `code_auto`: crear o reactivar una membresía (núcleo M1) | **+1** | Sí (cuando el modo no es `invite_only`) |
| M1 / C6 con membresía ya `active`/`pending` (`ALREADY_MEMBER`) | 0 | Sí (la decisión se toma después de HOLD). Coste: serializa, pero no rechaza: no consulta el límite |
| B7 `pending` → `active` (X1-a) | 0 | No |
| C8 aprobar: membresía `pending` → `active` | 0 | No |
| C7, B3 (X2-a), UNENROLL, F1 | 0 | No |
| E8a `ANONYMIZED` (estudiante) | **−1** | **No:** una baja no puede producir un exceso |
| A4 (suspender o retirar) | −1 | No está modelada |
| Fixtures, preparación de escenarios, INT-19 | Datos del arnés, sin guardia | No: el análisis estático las clasifica como arnés |

### 3.2 Clave y orden

- **Clave:** `capacidad(org) = pocg_akey(1, 2, org)`, R1 sub 2. Con las claves de 64 bits, `(1, 2)` va justo después de la
  organización `(1, 1)` y antes de R2. **El orden global R1–R9 no cambia.**
- **Secuencia de M1:** R1 C org → **R1 sub 2 X capacidad** → R2 C perfil → R3 sub 0 X ranura (org, usuario, rol) → R3 X
  {descubierta, nueva} → [R4 C K → R7 X] → HOLD.
- **Secuencia de C6:**
  1. Lee la organización de K **sin bloqueo**. `classes.organization_id` es inmutable (la guardia rechaza cambios de identidad).
  2. R1 C org.
  3. Lee el modo **bajo R1 C**: ningún cambio de modo puede confirmarse mientras C6 lo retiene, porque cambiarlo exige R1 X.
  4. [Si el modo no es `invite_only`: R1 sub 2 X capacidad, R2 C perfil, R3 sub 0 X ranura.]
  5. R3 X membresía o membresías → R4 C K → R6 X código → R7 X → HOLD.
- **Recuento:** `SELECT count(*)` **después de HOLD**, con índice parcial por organización.
  - Las altas que lo aumentan están serializadas por la clave de capacidad.
  - Un bloqueo de aviso de transacción se libera al confirmar, así que el siguiente lector (READ COMMITTED, instantánea por
    sentencia) ve todas las altas confirmadas.
- **Bajas concurrentes:** E8a no toma la clave. Mientras no confirma, su membresía sigue contando. El resultado posible es un
  rechazo **conservador** (`ENTITLEMENT_LIMIT` con una plaza que se libera justo después), **nunca un exceso**.
- **Ciclos:** no aparece ningún ciclo.
  - Todas las operaciones toman la capacidad de **una** sola organización, después de su R1 C y antes de cualquier R2–R9.
  - La operación auxiliar nueva ORG_UPDATE toma solo R1 X.
  - No hay ninguna espera de un rango menor mientras se retiene uno mayor. Lo comprueba `static_checks` (orden global).
- **Guardia** (cierra las rutas alternativas):
  - INSERT en `memberships` con `role = student` y estado contado exige **capacidad X**.
  - UPDATE de una de estudiante que entra en el conjunto contado (estado previo no contado, nuevo contado, sin anonimizar)
    exige **capacidad X**.
  - UPDATE de `organizations` exige R1 X.
  - UPDATE de `class_join_codes.use_count` exige R6 X (ya existe).
- **ORG_UPDATE** (auxiliar de prueba, R1 X): cambia el estado o el modo de la organización. **No cambia `max_students`**.
  Rebajar un límite por debajo del recuento es una política de planes que el maestro no define, y no la invento. V11 sigue
  siendo una invariante estricta.

### 3.3 `max_uses` (C6)

- **Bloqueo:** C6 ya toma R6 X del código y relee después de HOLD. La comparación `use_count < max_uses` (nulo = ilimitado) y el
  incremento ocurren bajo ese bloqueo. **No cambia el protocolo.**
- **Cuándo se gasta un uso:** solo en `CREATED` o `REACTIVATED_PENDING`, y en la reactivación de `code_auto` (X3).
- **V12 (invariante nueva):** `use_count ≤ max_uses`.

## 4. Matriz de operaciones afectadas

### 4.1 Bloqueos

Las secuencias en negrita son nuevas o cambian.

| Operación | Secuencia de bloqueos v0.3.8 | Cambios |
|---|---|---|
| M1 (interna) | R1 C, **R1² X (si `role = student`)**, R2 C, **ranura (org, usuario, rol)**, R3 X, [R4 C, R7 X] | Capacidad, ranura por rol, sin `ROLE_MISMATCH`, `target_status` ∈ {`active`, `pending`} (X1-a), D5-b |
| **B5** (nueva, pública) | Igual que M1 (`role = student`, `target = pending`, perfil `provisioned`) | Traduce los códigos de M1 (§4.2) |
| C6 | **R1 C**, [**R1² X, R2 C, ranura**], R3 X, R4 C, R6 X, R7 X | Entrada: **usuario** (perfil) en vez de membresía. Modos, D5-c, `max_uses`, organización activa |
| B3 | R1 C, R3 X, R4 C, R6 X, R7 X | Comprueba **organización activa** y **clase activa** (D5-d) |
| B7 | R2 X, R3 X, R4 C, R6 X, R7 X | Membresía `pending` → `active` (X1-a). Sin cambios de bloqueos |
| C7 | R3 C, R4 C, R7 X | Orden de validación (H24) |
| C8 | R3 X, R4 C, R7 X | R-2; al aprobar activa la membresía `pending` |
| C1 | R1 C, R3 C | H25 |
| C4 | R3 C, R4 X | H25 y H26 |
| C3, ARCHIVE | R3 C, R4 X | H26 / X5 |
| TURN_END | R8 X, R9 X | X5 (contrato de F5) |
| **ORG_UPDATE** (auxiliar nueva) | R1 X | Para T-MODE-4 y T-ORG |
| E8a, F1, UNENROLL, J-expire | Sin cambios | E8a: ganchos de V5 en la mezcla |

### 4.2 Traducción de códigos internos (R-3)

| Interno (M1) | B5 | B3 | C6 | Información conservada |
|---|---|---|---|---|
| `CREATED` / `REACTIVATED` / `ALREADY_MEMBER` | `OK` + `membership_status` | (X2-a: B3 no llama a M1) | `OK` / `REACTIVATED_PENDING` / `ALREADY_*` + `membership_status` y `enrollment_status` | El estado final de las dos filas va en el resultado |
| `PROFILE_INVALID` | `VALIDATION_FAILED` (el maestro B5 exige «sin perfil previo») | — | `CODE_INVALID` | Motivo interno solo en el registro del servidor |
| `VALIDATION_FAILED` | `VALIDATION_FAILED` | — | — (C6 no lo produce) | — |
| `ORG_UNAVAILABLE` | `ORG_UNAVAILABLE` | `ORG_UNAVAILABLE` | `CODE_INVALID` (uniforme del maestro C6) | — |
| `CLASS_INVALID` | `VALIDATION_FAILED` (clase opcional de B5) | `INVITATION_INVALID` | `CODE_INVALID` | — |
| Capacidad | `ENTITLEMENT_LIMIT` / `INTERNAL` | — | `ENTITLEMENT_LIMIT` / `INTERNAL` | `details.key = max_students` |
| `ROLE_MISMATCH` | **Eliminado** (R-1) | | | |

**TURN_END** (X5): `OK` (confirmado), `ALREADY_COMMITTED`, `TURN_EXPIRED` (turno vencido, en `reserved` o ya `expired`; el
cliente ve `TURN_FAILED`), `NOT_FOUND`.

**Resultado con el estado final:** cada resultado de éxito lleva el estado final, así que **no se pierde información**.

- Se añaden los campos `membership_status` y `enrollment_status`.
- En la PoC se guardan en `Op.final_state` y las pruebas los comparan con la base de datos.

## 5. Plan de pruebas y mutaciones

### 5.1 Pruebas secuenciales nuevas (V-I)

Todas comprueban el estado final de **todas** las entidades afectadas: perfil, membresías, inscripción, invitación o código,
`use_count` y el recuento.

| Grupo | Casos |
|---|---|
| Roles (R-1) | Coexistencia profesor + estudiante; reactivar o retirar uno sin cambiar el otro; E8a por rol |
| Capacidad | Límite exacto; idempotente con la capacidad completa; reactivación al límite; límite nulo → `INTERNAL` (y que una operación sin aumento no lo consulte); `ALREADY_MEMBER` al límite |
| `max_uses` | Último uso; agotado + ya inscrito → `ALREADY_ENROLLED` sin cambiar `use_count`; agotado + **revocado, vencido o ajeno** → `CODE_INVALID`; reactivación que gasta el último uso; nulo = ilimitado |
| Modos | `invite_only` sin membresía → `CODE_INVALID`; `code_with_approval` → membresía e inscripción `pending`; `code_auto` → las dos `active`; reingreso con `code_auto` (X3); C8 aprueba y activa la membresía `pending` |
| Organización y clase | B3 y C6 con la organización suspendida; B3 con la clase archivada (invitación sin consumir); B7 con la clase archivada (activa e inscribe) |
| H24 | C7: inexistente, ajena activa y ajena archivada → **el mismo** `NOT_FOUND`; propia archivada → `CLASS_ARCHIVED` |
| H25 | C1/C4 con un profesor de otra organización → `TEACHER_INVALID` y la clase sin cambios |
| H26 | C4 al mismo titular, ARCHIVE o C3 ya en el estado pedido, titular distinto, TURN_END `committed`/`expired` → resultado de X5 **y** estado sin cambios. Comprobación genérica «éxito ⇒ postcondición» |
| R-2 | C8 sobre `active` o `removed` → `INVALID_STATE_TRANSITION` |
| B7 (§5 del cierre) | Idempotencia (segunda llamada → `INVITATION_INVALID`, estado igual); `PROMOTED` con el estado completo |
| M1 (§5 del cierre) | `ALREADY_MEMBER/PROMOTED`; `REACTIVATED/{CREATED, PROMOTED, ALREADY_ENROLLED, ALREADY_PENDING}`; clase archivada, organización suspendida y `pending` con membresía existente |

### 5.2 Pruebas de concurrencia nuevas

Órdenes A/B × 200 y carrera × 10.000 por pasada.

| Id | Escenario | Mutación que debe detectarse |
|---|---|---|
| T-CAP-1 | Última plaza: dos B5 (estudiantes distintos) en la misma organización | **MUT-CAP**: sin la clave de capacidad → V11 / comprobación posterior |
| T-CAP-2 | Última plaza: B5 frente a C6 `code_auto` (rutas distintas) | MUT-CAP |
| T-CAP-3 | Última plaza: dos C6 `code_with_approval` en **clases distintas** | MUT-CAP |
| T-CAP-4 | E8a (baja) frente a B5 al límite: rechazo conservador u `OK`, **nunca un exceso** | — |
| T-USE-1 | Último uso: dos C6 del mismo código, estudiantes distintos | **MUT-USE**: C6 sin R6 → V12 / comprobación posterior |
| T-USE-2 | Reactivación que gasta el último uso frente a un alta | MUT-USE |
| T-MODE-4 | ORG_UPDATE (cambio de modo, R1 X) frente a C6 (R1 C) | **MUT-MODE**: C6 sin R1 → falta el bloqueo esperado o incoherencia del orden de *commit* |
| T-ACT-2 | ARCHIVE (R4 X) frente a B3 y frente a B7 | Existentes (R4) |
| T-ROLE-1 | Dos M1 del mismo usuario, roles distintos, en paralelo → dos filas, sin espera | **MUT-ROLE**: ranura sin rol → falta la espera / la coexistencia se rompe |
| T-ROLE-2 | E8a (estudiante) frente a M1 (profesor) del mismo usuario | — |
| B7 × E8a, B7 × C7 | Del §5 del cierre | MUT-R1, MUT-R2 |
| M1 × UNENROLL, M1 × C7 | Del §5 del cierre | MUT-R2 |
| V-P | B7 frente a M1 (actualizado a X1-a) | MUT-P1 |

### 5.3 Invariantes y controles negativos

- **V10** (profesor de otra organización), **V11** (recuento ≤ límite) y **V12** (`use_count ≤ max_uses`).
  - Están en `verify.py` y se comprueban en todas las etapas que ya comprueban V1–V9.
  - Cada una con su **corrupción en INT-19**, que debe detectarse con los datos válidos sin hallazgos.
- **V5 en la mezcla:** control negativo de una mutación de E8a que devuelve `ANONYMIZED` sin anonimizar, y otra que devuelve
  `DEFERRED` sin relación. Las dos deben detectarse.
- **H26:** mutación de ARCHIVE que devuelve `OK` sin escribir; debe detectarla la comprobación genérica.
- **Siguen vigentes** todas las mutaciones existentes (`MUT-K1_byid_por_lectura`, `MUT-K2_sin_ranura`, `MUT-K2_reactiva_anonimizada`, `MUT-R1`, `MUT-R2`, `MUT-P1` y las omisiones de coverage). Ninguna
  se elimina.

### 5.4 Batería (todas las etapas sobre el mismo commit)

- **Bloques:** A–D, en dos pasadas (semillas 1001 y 2002), con `pscen` dentro de A/C.
- **Mezcla:** con V5, V10–V12, B5/C6 con modos y límites ajustados para provocar `ENTITLEMENT_LIMIT` y `CODE_INVALID` por usos.
- **Después:**
  - consolidado con `--expect-commit`;
  - pruebas negativas del informe;
  - D1, D1b (rutas nuevas), D2, D5 y D6;
  - análisis estático;
  - coste de la clave de capacidad (rendimiento de B5 por organización con W = 8/32, solo medición: **no hay umbral en la
    especificación y no lo invento**);
  - C9-7 sin cambios;
  - manifiestos SHA-256.

## 6. Riesgos de concurrencia y compatibilidad

| Riesgo | Mitigación o prueba |
|---|---|
| La clave de capacidad serializa todas las altas de estudiantes de una organización (incluidas las idempotentes) | Se mide el coste. E8a y C3 (C9-7) no la toman. Si el rendimiento resulta inaceptable, la alternativa es tomarla solo después de descubrir que hace falta (requiere una relectura) |
| C6 lee la organización de K sin bloqueo | `classes.organization_id` es inmutable (guardia). Una clase inexistente da `CODE_INVALID` sin bloquear R1 de una organización arbitraria |
| C6 toma bloqueos condicionados al modo leído | El modo se lee bajo R1 C. ORG_UPDATE necesita R1 X, así que el modo no cambia hasta el *commit* de C6 (T-MODE-4) |
| Rechazo conservador por una baja concurrente | Documentado; T-CAP-4 demuestra que no hay exceso |
| **Cambio de entrada de C6 (usuario en vez de membresía)** | Todos los escenarios de C6 (CON-37a, R-*, mezcla) pasan a dar el perfil. Las organizaciones de prueba usan `invite_only` por defecto, así que **el contrato de CON-37a (tabla C.6) no cambia** |
| X1-a cambia `target_status` de M1 y los datos de B7, V-P, kscen e integrity | Documentado como desviación. Los criterios no cambian |
| R-1 cambia la clave de la ranura | Hay que cambiar a la vez SPEC, la guardia, los guiones de pgbench (C9-7 usa las mismas funciones) y las recetas de D1b. La comprobación COL-0 de colisiones de claves debe seguir pasando |
| E8a con varias membresías del usuario | E8a ya trabaja por id de membresía. T-ROLE-2 lo demuestra |
| Muchas superficies de cambio a la vez | Un solo conjunto, después la batería completa sin reutilizar evidencia. Ante cualquier fallo se conserva, se diagnostica y se corrige antes del veredicto |

## 7. Fuera de alcance (lo mantengo así salvo que digas lo contrario)

- B3 completo con creación de membresía (X2-a).
- Rebajar `max_students` por debajo del recuento.
- A4, B4, B6, B8 y el `claim_nonce` de B7.
- El recuento por inscripciones (D5-a opción C).
- Supabase y producción.
