# PoC-G v0.3.7: cierre de decisiones pendientes y preparación del siguiente gate

- **Referencia histórica:** el commit probado de v0.3.7 sigue siendo `9f20376`. Su consolidado es **APROBADO (local)**, solo en
  PostgreSQL 16 local; no es Supabase ni producción.
- **Commit `a1a2e05`:** añade la prueba V-P (§2). Solo toca código de prueba: `ops.py`, el esquema y la guardia no cambian.
  Su evidencia está en `results/v037b/`, separada de la batería.
- **Resto de cambios:** documentales. No se repitió la batería C.9 (§10).
- **Fuentes consultadas** (leídas en su versión vigente el 2026-12-17, no de copias anteriores):
  - maestro v0.3, revisión 12;
  - v0.2, revisión 6;
  - parches v0.3.1, v0.3.2, v0.3.3 y v0.3.4.

**Correcciones a mis propios documentos:**

- El catálogo de errores del maestro es el **§9**, no el §10 (el §10 es la matriz de pruebas). Lo cité mal en
  `DECISIONES_v037.md` §6.3 y en `INFORME_v037.md` §7.3. Ya está corregido en ambos, con una nota.
- El punto «validaciones heredadas de B3/B7» mezclaba operaciones: `max_uses` y los modos de ingreso son reglas de **C6**, no de
  B3/B7 (§6).

## 1. Matriz de decisiones D1–D5

| # | Decisión | Estado | Qué falta para cerrarla |
|---|---|---|---|
| D1 | R2 C del perfil en M1 | **Cerrada.** Todas las escrituras del perfil toman R2 X (§2.1) y la prueba V-P pasó en dos pasadas (§2.2) | — |
| D2 | `NOT_FOUND` ante relaciones que no corresponden | **Cerrada para F1** y para las operaciones de v0.3.7. **No es nueva:** es la regla del maestro §6.1 y §9. La revisión encontró tres desviaciones en otras operaciones, que no se corrigen aún (§3.1) | Corregir C7 (fuga de existencia) en el siguiente conjunto de cambios |
| D3 | Catálogo de resultados | **Redactado** (§3) | Tres entradas dependen de decisiones nuevas (R-1 a R-3, §7). Cuando las resuelvas, lo paso al parche del maestro |
| D4 | Historial de retiradas | **Cerrada como limitación** (§9). `audit_events` queda como **requisito obligatorio** de producción. La PoC no tiene esa trazabilidad y no se simula | — |
| D5 | Validaciones heredadas | **Abierta**, como pediste. Están la matriz (§6) y la propuesta de cambios (§7). No se ha modificado código | Cuatro decisiones tuyas (D5-a a D5-d, §7.1) |

## 2. R2 C en M1 y rutas de escritura del perfil (D1)

### 2.1 Inventario de escrituras de `profiles`

| Ruta | Escritura | Bloqueo | Comprobado por |
|---|---|---|---|
| B7 (`ops.py`, `UPDATE profiles SET account_status='active'`) | UPDATE | **R2 X** del perfil, primer paso de B7 | Guardia (`profiles UPDATE` exige R2 X; si no, PX001); matriz SPEC, auditoría `pg_locks` y omisión `B7 sin R2` (V-ADV-1); análisis estático (B7 y M1 con el mismo orden) |
| Cualquier otra operación (`Op`) | — | — | **Ninguna otra operación escribe `profiles`.** La guardia es de denegación por defecto: un INSERT o DELETE de `profiles`, o un UPDATE sin R2 X, da PX001. El análisis estático no encuentra otras escrituras en operaciones |
| Fixtures, mezcla y preparación de escenarios | INSERT y UPDATE | Ninguno | Escrituras **del arnés**, por la conexión sin guardia y fuera de cualquier operación medida. El análisis estático las clasifica como «ARNÉS» |

- **Orden global:** B7 toma R2 X (sin R1). M1 toma R1 C → R2 C → R3 sub 0 → R3 sub 1. Ambas respetan el orden R1–R9, y lo comprueba
  `coverage.static_checks`.
- **Fuera del modelo:** en el maestro, B5 crea el perfil (`provisioned`) y B8 lo cambia. Ninguna de las dos está modelada.
  Cuando se implementen, **deben tomar R2 X**: es un requisito para las funciones reales (§9).

### 2.2 Prueba V-P (nueva, commit `a1a2e05`)

- B7 activa el perfil (R2 X) mientras M1, en **otra** organización, decide según ese mismo perfil (R2 C). Estar en otra
  organización hace que el único conflicto entre las dos sea R2.
- **Mutación MUT-P1:** M1 sin R2.

| Escenario | Orden A (M1 retiene; B7 debe esperar en R2) | Orden B (B7 retiene; M1 debe esperar en R2) |
|---|---|---|
| P-B7-M1s (M1 `suspended`, exige perfil `pending`) | B7 `OK`, M1 `CREATED` | B7 `OK`, M1 `PROFILE_INVALID` |
| P-B7-M1a (M1 `active`, exige perfil `active`) | B7 `OK`, M1 `PROFILE_INVALID` | B7 `OK`, M1 `CREATED` |

**Comprobaciones posteriores de cada iteración:**

- B7 queda completo: perfil, membresía, inscripción e invitación.
- La membresía de M1 en O2 es la que corresponde al orden.
- V1–V9 están limpias en las dos organizaciones.
- En la carrera, el orden de *commit* tiene que ser coherente con el resultado. Si M1 confirmara una decisión tomada con el
  estado anterior del perfil después del *commit* de B7, falla `commit_order`.

**Resultados** (`results/v037b/pscen_pass{1,2}`, commit `a1a2e05`, árbol limpio):

| Celda | Pasada 1 (semilla 1001) | Pasada 2 (semilla 2002) |
|---|---|---|
| P-B7-M1s A / B | 200/200 y 200/200; espera observada 200/200 en cada orden | 200/200 y 200/200; ídem |
| P-B7-M1a A / B | 200/200 y 200/200; espera observada 200/200 | 200/200 y 200/200; ídem |
| P-B7-M1s carrera | 10.000/10.000 (`CREATED` 4.177, `PROFILE_INVALID` 5.823) | 10.000/10.000 (4.033 / 5.967) |
| P-B7-M1a carrera | 10.000/10.000 (`CREATED` 6.001, `PROFILE_INVALID` 3.999) | 10.000/10.000 (5.887 / 4.113) |
| MUT-P1 (M1 sin R2) | Detectada 80/80 | Detectada 80/80 |
| Interbloqueos / tiempos de espera en el registro | 0 / 0 | 0 / 0 |

**Cómo se detectó la mutación.** Se detectó en las cuatro celdas por el **comportamiento**:

- falta el bloqueo esperado;
- el resultado no coincide con el esperado;
- en los órdenes en que M1 confirma después de B7: incoherencia del orden de *commit* y fallo de la comprobación posterior.

En dos celdas, además, la guardia de prueba rechazó el INSERT de M1 sin R2 (PX001). Por tanto, la detección no depende de la
guardia.

**Veredicto de cada pasada:**

- **V-P: APROBADO (local).**
- Los demás criterios figuran como NO EJECUTADO, porque esta ejecución es **solo la etapa `pscen`**. No es una batería: el
  consolidado de v0.3.7 sigue siendo el de `9f20376`.
- `results/v037b/SHA256SUMS_v037b.txt` lista los ficheros de esta evidencia.

## 3. Catálogo de resultados, con trazabilidad al maestro (D3)

**Regla del maestro (§9):** los errores van con `{error: {code, message, retryable, request_id, details}}`, y los éxitos como
resultado estructurado (`ok`, `code`, detalles; §6.1).

**Propuesta:** los códigos de éxito de la PoC (`REACTIVATED`, `PROMOTED`, `ALREADY_*`…) **no son errores**. Van en el resultado de
éxito como `outcome`, junto al estado final (`enrollment_status`, `membership_status`). Así no se añade ningún código al catálogo
de errores.

**Leyenda de la columna «Maestro»:**

- **Existe:** ya está definido en el maestro o en un parche (se indica dónde).
- **Nuevo:** no figura en ninguna fuente.
- **Desviación:** la PoC usa otro código para un caso que el maestro ya define.

### 3.1 Éxitos (`ok = true`)

| `outcome` | Operaciones | Maestro | Condición | Estado final | Transición o idempotente | Reintento | Backend | Frontend |
|---|---|---|---|---|---|---|---|---|
| `OK` (creación) | C6, C7, B3, B7 | Existe (resultado de cada ficha) | No había fila (K, S) | C6: inscripción `pending`; C7, B3, B7: `active` | Transición (alta) | No aplica | C6 suma un uso. Auditoría `enrollment.requested` (C6) o `enrollment.created` | C6: «solicitud enviada»; resto: «inscrito» |
| `REACTIVATED` | C7, B3, B7; M1 (membresía o inscripción) | **Nuevo** (el maestro dice «crea o reactiva» sin código) | Fila `removed` (inscripción) o `removed`/`suspended` (membresía) | `active` (M1: el estado pedido) | Transición; **reutiliza la fila histórica** | No aplica | Requiere el evento `enrollment.reactivated` en `audit_events` (D4) | Igual que una alta: «inscrito» |
| `REACTIVATED_PENDING` | C6 | **Nuevo.** Cierra la [RECOMENDACIÓN; PENDIENTE] del maestro C6 («un retirado que vuelve a canjear queda en `pending`»), aprobada como D1 | Inscripción `removed` | `pending`; **gasta un uso** | Transición | No aplica | `enrollment.requested` | «Solicitud enviada; el profesor debe aprobarla» |
| `PROMOTED` | B3, B7; M1 con `klass` | **Nuevo** | Inscripción `pending` | `active` | Transición | No aplica | `enrollment.approved` (origen: invitación) | «Inscrito» |
| `ALREADY_ENROLLED` | C6, C7, B3, B7; M1 | **Existe la semántica** (C6: «ya inscrito y activo: éxito idempotente sin gastar un uso»; C7: «idempotente»); el nombre es nuevo | Inscripción `active` | Sin cambios; C6 no gasta uso | **Idempotente** | Sí, seguro | Sin evento (no hay mutación). B3 y B7 sí consumen la invitación (`accepted`) | «Ya estás inscrito» |
| `ALREADY_PENDING` | C6, C7; M1 | **Nuevo** | Inscripción `pending` | Sin cambios; C6 no gasta uso; C7 **no** activa (la aprobación sigue en C8) | Idempotente | Sí | Sin evento | C6: «tu solicitud sigue pendiente»; C7: «pendiente de aprobación (C8)» |
| `CREATED` / `ALREADY_MEMBER` | M1 (interno) | Nuevo, **solo interno** (M1 es el núcleo de la PoC, no una función del maestro) | Sin membresía viva / membresía ya en el estado pedido o `active` | Membresía creada / sin cambios | Transición / idempotente | — | Lo traduce la función que llama (B3, B5, C6, A4) | No llega al cliente |
| `ANONYMIZED`, `ALREADY_ANONYMIZED`, `DEFERRED(motivo)`, `NOT_ELIGIBLE` | E8a | Existe (parches v0.3.2–v0.3.4, cierre v0.3.4 C.6) | — | — | — | — | Sin cambios en v0.3.7 | — |
| `OK` | C8, UNENROLL, F1, TURN_END | Existe | Transición válida | C8: `active`; UNENROLL: `removed`; TURN_END: `committed` | Transición. UNENROLL **nunca** devuelve `OK` sin transición (D7) | No aplica | `enrollment.approved`, `enrollment.removed` | — |

### 3.2 Errores (`ok = false`)

| Código | Operaciones (PoC) | Maestro | Condición | Estado final | Reintento (§9) | Backend | Frontend |
|---|---|---|---|---|---|---|---|
| `NOT_FOUND` | C7, C8, UNENROLL, F1, TURN_END, E8a | **Existe** (§6.1, §9: «recurso ajeno o inexistente → el mismo `NOT_FOUND`») | Entidad inexistente o de otra organización/contexto (D2) | Sin cambios | No | Métrica | «No encontramos esto o ya no tienes acceso». No revela si existe |
| `INVALID_STATE_TRANSITION` | UNENROLL | **Existe** (C8 del maestro) | Inscripción ya `removed` (D7) | Sin cambios | No | Métrica | «Esta acción no está disponible ahora» |
| `CODE_INVALID` | C6 | **Existe** (uniforme) | Código inexistente, revocado, vencido, de otra clase u organización; estudiante no válido | Sin cambios; no gasta uso | Con otro código | Intento fallido agregado | «Código no válido o vencido» |
| `INVITATION_INVALID` | B3, B7 | **Existe** (uniforme) para B3. **Desviación en B7:** el maestro B7 devuelve `CODE_INVALID` / `CLAIM_EXPIRED` porque trabaja con `claim_nonce`, que la PoC no modela | Invitación inexistente, usada, de otra clase o estudiante; perfil u organización que no corresponde | Invitación sin consumir | Con otra invitación | Ídem | «Código no válido o vencido» |
| `ORG_UNAVAILABLE` | M1 | Existe | Organización no activa | Sin cambios | No | Alerta | Mensaje del §9 |
| `VALIDATION_FAILED` | M1 | Existe | Entrada inválida (`target_status`, rol, `klass` con rol ≠ estudiante) | Sin cambios | Tras corregir | Métrica | — |
| `TURN_EXPIRED` | TURN_END | **Existe y es interno** (maestro F5 y §4; parche v0.3.1 F5). **No es una decisión nueva:** v0.3.7 solo hace cumplir la regla | Turno `reserved` vencido en el instante efectivo | El turno sigue `reserved`; J-expire lo marca `expired`; el texto se descarta | — | Se transforma | El cliente ve `TURN_FAILED` (§9) |
| `ENTITLEMENT_LIMIT` | — (no implementado; D5) | Existe (B3, B4, B5, B7, C6, C7, C8) | Límite del plan (`details.key`) | Sin cambios | No | Evento de negocio | «Tu plan no permite añadir más» |
| `PROFILE_INVALID` | M1 (interno) | **Nuevo, interno** | El perfil no está en el estado que exige D5 | Sin cambios | — | La función que llama lo traduce. Propuesta: B3 → `INVITATION_INVALID`; B5 → `VALIDATION_FAILED` («sin perfil previo»); C6 → `CODE_INVALID`; A4 → `INVALID_STATE_TRANSITION` | No llega al cliente |
| `ROLE_MISMATCH` | M1 (interno) | **Nuevo, interno.** **Depende de R-1** (§7.2): con la regla de v0.2 («cambiar de rol crea otra fila») **desaparecería** | Hay una membresía viva del par con otro rol | Sin cambios | — | Ídem | — |
| `ENROLLMENT_INVALID` | C8 | **Desviación** (existe en la PoC desde `2ecca4d`) | Aprobar una inscripción que no está `pending` | Sin cambios | — | **Debe ser `INVALID_STATE_TRANSITION`** (maestro C8). Se corrige con el siguiente cambio de código (R-2) | — |
| `CLASS_INVALID` | C7, C3, M1 | **Desviación** | C7: clase archivada, inexistente o ajena (§3.3); C3: clase no archivada o de otro titular; M1: clase inexistente, ajena o no activa | Sin cambios | — | Propuesta: C7 archivada propia → `CLASS_ARCHIVED`, ajena o inexistente → `NOT_FOUND`; C3 → `INVALID_STATE_TRANSITION`; M1 → lo traduce quien llama | — |
| `TEACHER_INVALID` | C1, C3, C4 | Existe para C4. En C1 y C3 el maestro usa `FORBIDDEN` (autorización del actor, que la PoC no modela) | Profesor no activo | — | — | — | — |
| `NOT_RESERVED` | TURN_END | **Nuevo, interno** | Turno ya `committed` o `expired` | Sin cambios | — | Propuesta según F5: `expired` → `TURN_EXPIRED`; `committed` → idempotente por `dedupe_key` (`CONFLICT` si los datos difieren) | No llega al cliente |

### 3.3 Revisión de la política de privacidad (D2) en todas las operaciones de la PoC

| Operación | Inexistente | De otra organización | ¿Se distinguen? |
|---|---|---|---|
| F1, C8, UNENROLL, TURN_END, E8a | `NOT_FOUND` | `NOT_FOUND` | No. **Conforme** |
| C6 | `CODE_INVALID` | `CODE_INVALID` | No. Conforme (código uniforme del maestro) |
| B3, B7 | `INVITATION_INVALID` | `INVITATION_INVALID` | No. Conforme |
| M1 (interna) | `CLASS_INVALID` / `ORG_UNAVAILABLE` | Ídem | No |
| **C7** | Clase inexistente → `CLASS_INVALID` | Clase ajena activa → `NOT_FOUND`; clase ajena archivada → `CLASS_INVALID` | **Sí: fuga de existencia y de estado (H24).** Corrección: comparar la organización antes que el estado; inexistente o ajena → `NOT_FOUND` |
| **C1, C4** | — | El profesor de otra organización **no se comprueba** | En producción lo impide la clave compuesta, que el esquema de la PoC no tiene. **H25:** ninguna invariante (V1–V9) vigila `classes.teacher_membership_id` entre organizaciones. Propuesta: V10 y comprobación en C1/C4 |
| C4, ARCHIVE (auxiliar) | `OK` sin transición | — | **H26:** devuelven `OK` aunque no cambien nada (el mismo patrón que H17). ARCHIVE es auxiliar de la mezcla; C4 no se usa en las rutas de v0.3.7 |

H24–H26 son hallazgos **nuevos** de este cierre. No estaban en la auditoría y no se han corregido: entran en el siguiente conjunto
de cambios (§7.3).

## 4. Estado de V5

- **Qué es V5** (plan PoC-G, C.7): una condición sobre el **resultado** de E8a, no sobre el estado de la base de datos.
  - `ANONYMIZED` ⇒ `anonymized_at` no nulo, estado `removed` y V1–V3 vacías.
  - `DEFERRED(motivo)` ⇒ `anonymized_at` nulo y existe la relación que motivó el aplazamiento.
  - No tiene consulta SQL propia: la comprueba el arnés (`verify.check_v5`) con el resultado de cada E8a.
- **Dónde se verifica:**
  - en cada iteración determinista y de carrera de `deterministic`, `race`, `kscen` y `rscen` (`det._check_common`);
  - en INT-19, para el resultado de cada E8a y con una autoprueba sobre estados falsificados.
  - Cuenta para C9-1, que, igual que en el plan («en CON-36 a CON-40, ambos órdenes y carrera libre»), **no incluye la mezcla**.
- **Por qué no aparece en la tabla de la mezcla:** esa tabla muestra las consultas de estado V1–V4 y V6–V9 al final de cada
  ejecución. V5 no es una consulta de estado, y **la mezcla no la comprueba**: no llama a `check_v5`.
- **¿Se ejecutó en las cuatro mezclas?** **No.** En ellas hubo:
  - 37.156 resultados `ANONYMIZED`;
  - 123.868 `DEFERRED(…)`;
  - 45.670 `ALREADY_ANONYMIZED`.

  De esos resultados solo se comprobó que pertenecían al conjunto permitido.
- **¿Omisión de presentación o limitación de cobertura?** **Es una limitación de cobertura**, no solo de presentación:
  - La mitad `ANONYMIZED` queda cubierta en parte por las consultas de estado. V4 vigila que «anonimizada ⇒ `removed`», y V1–V3
    vigilan que no queden relaciones.
  - Lo que **no** se comprobó en la mezcla:
    - que un `ANONYMIZED` tuviera `anonymized_at`;
    - que un `DEFERRED` dejara `anonymized_at` nulo;
    - que la relación del aplazamiento existiera en el instante de E8a.
  - Esto no invalida C9-1, que se definió así. Pero **la mezcla no aporta evidencia de V5**.
- **Propuesta (§8):** comprobar V5 en la mezcla con el resultado de cada E8a.
  - `anonymized_at` y estado, consultados justo después del *commit*.
  - La relación del aplazamiento, comprobada **dentro** de la transacción de E8a, porque al final de la mezcla puede haber
    cambiado legítimamente.
- **No se modificó ningún resultado histórico.**

## 5. Cobertura de B7 y de M1 con `klass` (V-R y V-I frente a la mezcla)

### 5.1 Pruebas deterministas y de concurrencia

| Caso | V-I (secuencial, ×200) | V-R / V-P / kscen (concurrencia) | D1b (auditoría de rutas, solo bloqueos y resultado) | ¿Se comprueba el estado final? |
|---|---|---|---|---|
| B7 creación (`OK`) | — | P-B7-M1* (B7 siempre `OK`) | Sí | Sí, en P-B7-M1* (perfil, membresía, inscripción, invitación) |
| B7 reactivación (`REACTIVATED`) | I-B7-removed | R-UN-B7 orden B y carrera | Sí | Sí (inscripción, invitación, membresía, perfil) |
| B7 promoción (`PROMOTED`) | I-B7-pending | — | Sí | **Solo la inscripción** (no la membresía, el perfil ni la invitación) |
| B7 ya activa (`ALREADY_ENROLLED`) | — | R-UN-B7 orden A | Sí | Sí (inscripción, invitación) |
| B7 idempotencia (segunda llamada) | **No** | — | — | **Falta** |
| B7 rechazos (perfil, invitación, clase u organización que no corresponden) | N-B7-* (4 casos) | — | Sí | Sí (sin inscripción; perfil o membresía intactos según el caso) |
| B7 reactivación frente a E8a, C7 o C6 | — | **No** (solo frente a UNENROLL) | — | **Falta** |
| M1 `klass`, membresía viva + inscripción `removed` | I-M1-enr-removed (y la repetición idempotente) | R-E8a-M1 | Sí | Inscripción y número de filas; **no el estado de la membresía** |
| M1 `klass`, membresía viva sin inscripción | I-M1-member-klass | — | Sí | Inscripción |
| M1 `klass`, membresía retirada + inscripción retirada | I-M1-reactivate-both | K2-1 (frente a E8a) | Sí | Ambas |
| M1 `klass` con `enroll_status = pending` | I-M1-enroll-pending | — | Sí | Inscripción |
| M1 `klass`, membresía viva + inscripción `pending` → `ALREADY_MEMBER/PROMOTED` | **No** | — | Sí (solo bloqueos y resultado) | **Falta** |
| M1 `REACTIVATED/CREATED`, `REACTIVATED/PROMOTED`, `REACTIVATED/ALREADY_ENROLLED` | **No** | — | Sí (solo bloqueos y resultado) | **Falta** |
| M1 `klass`, rechazos con membresía existente | ROLE_MISMATCH (×2), CLASS_INVALID (clase ajena) | — | Sí | Sí |
| M1 `klass`, membresía existente + clase **archivada** / organización suspendida / `target_status = suspended` | **No** | — | Parcial | **Falta** |
| M1 `klass` frente a UNENROLL o C7 sobre el mismo par | — | **No** | — | **Falta** |

### 5.2 Rutas ejecutadas en la mezcla (no son pruebas dirigidas)

| Ruta | Veces, dos pasadas | Comprobación |
|---|---|---|
| B7 | `OK` 82.465; ninguna reactivación ni promoción | Resultado permitido; V1–V9 al final |
| M1 | `CREATED/CREATED` 24.470; sin `klass`: `CREATED` 74.446, `ALREADY_MEMBER` 48.440, `REACTIVATED` 379, `CLASS_INVALID` 16.395 | Ídem. **M1 con `klass` sobre una membresía existente no se ejecutó nunca** |

### 5.3 Conclusión

**No:** V-R y V-I no cubren completamente estos casos. Están cubiertos con comprobación de estado final:

- la reactivación de B7 (en secuencia y frente a UNENROLL);
- M1 con `klass` en tres de sus combinaciones de éxito;
- los rechazos principales.

Las combinaciones que solo pasó D1b, a la que le faltan comprobaciones de estado, y los huecos de la tabla son pruebas que hay
que añadir (§8).

## 6. Matriz de validaciones heredadas (D5)

**Leyenda de la columna «Bloqueo o restricción»:** «suficiente» significa que el bloqueo que ya toma la operación serializa la
comprobación con la escritura. «Hace falta uno nuevo» significa que no hay ninguno que lo haga.

| Regla | 1. Especificación | 2. B3 hoy (PoC) | 3. B7 hoy (PoC) | Otras operaciones afectadas (PoC) | 4. Validación que falta | 5. Resultado | 6. Bloqueo o restricción | 7. Pruebas |
|---|---|---|---|---|---|---|---|---|
| **`max_students`** | Derecho del **plan de la organización** (v0.2 §3.21 y §3.23), no de la clase. Se comprueba en B3 («capacidad de plan», al aceptar), B4/B5 («activos más pendientes»), B7, C6 `code_auto`, C7 y C8 (aprobar). Un límite no definido es un error de configuración, no ilimitado (v0.2). **Lo que se cuenta no está definido** (D5-a) | No lo comprueba | No lo comprueba | Ninguna lo comprueba; el esquema no tiene derechos | Recuento y comparación **bajo un bloqueo que serialice a todas las operaciones que aumentan el recuento en esa organización** | `ENTITLEMENT_LIMIT` con `details.key = max_students`. Los resultados idempotentes (`ALREADY_*`) **se resuelven antes** y nunca fallan por capacidad | **Hace falta uno nuevo.** Los bloqueos actuales son por clase (R4) o por estudiante (R3): dos altas en clases distintas no se esperan. Propuesta en §7.2 | Última plaza (§8): T-CAP-1 a T-CAP-5 |
| **Modos de ingreso** (`organizations.student_onboarding_mode`: `invite_only`, `code_with_approval`, `code_auto`) | **Solo para C6** (canje de código). B3 y B7 son invitaciones: ninguna fuente las condiciona al modo. `code_auto` solo en organizaciones individuales; un retirado que vuelve a canjear queda `pending` (D1) | No aplica (ninguna regla) | No aplica | C6 exige hoy una membresía activa (comportamiento `invite_only`) y crea la inscripción `pending` (`code_with_approval`). Es un híbrido; el esquema no tiene el modo | En C6, por modo: `invite_only` igual que hoy; `code_with_approval` crea o reactiva la membresía **`pending`** + inscripción `pending`; `code_auto` crea las dos `active`, comprobando capacidad | `CODE_INVALID` (`invite_only` sin membresía); `ENTITLEMENT_LIMIT` (`code_auto`) | **Hace falta uno nuevo:** C6 no toma R1. Leer el modo frente a un cambio de configuración (R1 X) exige R1 C en C6, que no rompe el orden (R1 va primero). `code_with_approval` crea membresías: **pasa por M1** (ranura R3 sub 0) | T-MODE-1 a T-MODE-4 |
| **`max_uses` del código** | `class_join_codes.max_uses` (nulo = ilimitado). Válido si está activo, vigente y `use_count < max_uses`. `use_count` se incrementa en la misma transacción que la inscripción. **Solo C6.** D1: la reactivación gasta un uso; lo idempotente, no | No aplica (las invitaciones son de un solo uso: `pending` → `accepted`) | No aplica | C6 incrementa `use_count` pero **no compara con `max_uses`**; la columna no existe en el esquema de la PoC | Comparar `use_count < max_uses` **bajo R6 X** antes de crear o reactivar | `CODE_INVALID` (uniforme). Sin decidir: ¿un estudiante ya inscrito con el código agotado recibe `ALREADY_ENROLLED` o `CODE_INVALID`? (D5-c) | **Suficiente:** C6 ya toma R6 X del código y relee después de HOLD; dos canjes del último uso se serializan | Último uso (§8): T-USE-1 a T-USE-4 |
| **Clase activa** | B3: «clase activa si es de clase» (maestro). B7: **no lo exige** ninguna fuente; el maestro solo valida `claiming` vigente e invitación no revocada. C6 y C7: clase activa | **No lo comprueba** | No lo comprueba (sin regla) | C6 y C7 sí; C8 no (el maestro no lo pide) | B3: comprobar `classes.status = 'active'`. B7: según D5-d | B3: `INVITATION_INVALID` (lista de errores de B3) o `CLASS_ARCHIVED` (D5-d). La invitación **no** se consume | **Suficiente:** B3 y B7 ya toman R4 C de la clase, y archivar o desarchivar (C3) toma R4 X | T-ACT-1, T-ACT-2 |
| **Organización activa** (adyacente; apareció al revisar) | B3: «organización activa»; C6: «clase y organización activas» | Toma R1 C pero **no lee el estado** | No lo comprueba | C6 y C7 no lo comprueban (no toman R1) | Leer `organizations.status` bajo R1 C | `ORG_UNAVAILABLE` (B3, en su lista); C6 → `CODE_INVALID` o `ORG_UNAVAILABLE` (decisión menor) | R1 C (B3 ya lo toma; C6 lo necesitaría igual que para el modo) | T-ORG-1 |

## 7. Cambios necesarios para cerrar D5

### 7.1 Decisiones que necesito (D5-a a D5-d)

**D5-a. Qué cuenta `max_students`.** Las fuentes no lo definen. Opciones:

- **A (recomendada):** membresías de estudiante **activas o pendientes** de la organización, sin anonimizar.
  - Es la única definición explícita («activos más pendientes», B4).
  - La capacidad se consume al **crear o reactivar** una membresía de estudiante (M1: B3, B5, C6 `code_with_approval`/`code_auto`,
    A4).
  - En C7, C8 y B7 la comprobación del maestro no puede fallar (no añaden membresías), así que se mantiene como aserción.
- **B:** solo membresías **activas**; se comprueba al activar (B7, C8 con membresía `pending`, `code_auto`, M1 `active`).
  - Coincide con v0.2 §3.9 («al activar se comprueba»).
  - B5 podría aprovisionar por encima del límite, y la activación fallaría después.
- **C:** estudiantes distintos con al menos una inscripción `active` o `pending`.
  - Exige un recuento por inscripción y que E8a, UNENROLL y C8-rechazar liberen plazas. Es la opción más cara.

**D5-b. Límite no definido en el plan:** ¿`INTERNAL` (error de configuración, como dice v0.2) o `ENTITLEMENT_LIMIT`? Recomiendo
`INTERNAL` con alerta.

**D5-c. Código agotado con un estudiante ya inscrito:** ¿`ALREADY_ENROLLED` sin gastar uso (recomendada: el estudiante ya está en
esa clase, así que no se revela nada) o `CODE_INVALID`?

**D5-d. B3 y B7 con la clase archivada:**

- B3: `INVITATION_INVALID` (recomendada; está en su lista y es uniforme) o `CLASS_ARCHIVED`.
- B7: o activar la cuenta y crear la inscripción igualmente (recomendada; ninguna fuente lo prohíbe, una clase archivada
  conserva sus inscripciones y el chat queda no disponible), o rechazar la activación completa.

### 7.2 Cambio del protocolo de bloqueos: una clave de capacidad por organización

- **Nueva clave de aviso** `R1 sub 2 = capacidad(organización)`, en exclusivo.
  - Se toma **inmediatamente después de R1 C** de la organización, y solo en las operaciones que aumentan el recuento (con la
    opción A: M1, y por tanto B3, B5, C6 y A4).
- **Por qué no R1 X:** R1 C lo toman F1 (cada mensaje) y E8a. Serializar todas las altas con todo el tráfico del chat de la
  organización arriesgaría C9-7 sin necesidad.
- **Por qué no un contador en una fila:**
  - Haría falta actualizarlo también al bajar (E8a, UNENROLL), con riesgo de deriva y un job de conciliación.
  - Su bloqueo de fila se adquiriría al escribir, fuera del orden por rangos.
- **Recuento:** `COUNT(*)` bajo la clave de capacidad (con índice). Las altas están serializadas por la clave y su bloqueo dura
  hasta el *commit*, así que el siguiente lector ve todas las altas confirmadas.
- **Las bajas no toman la clave.** Una baja concurrente sin confirmar todavía cuenta, así que el resultado puede ser un
  `ENTITLEMENT_LIMIT` **conservador**, nunca un exceso. Hay que documentarlo y probarlo (T-CAP-4).
- **Orden y ciclos:**
  - La clave está en el rango 1, después de la organización (sub 1) y antes de R2. Cada operación la toma para **una** sola
    organización.
  - El orden global sigue siendo R1 → … → R9, así que no aparecen ciclos.
  - B7 hoy no toma R1. Con la opción A no la necesita; con la B tomaría R1 C + capacidad antes de R2.
- **Guardia:**
  - INSERT de `memberships` de estudiante y reactivación de una membresía de estudiante exigen la clave de capacidad.
  - Con la opción B, también el paso a `active`.
- **`max_uses` y clase activa:** no cambian el protocolo (R6 X y R4 C ya cubren la carrera).
- **Modos de ingreso:** C6 añade R1 C (primero en su orden) y, con `code_with_approval` o `code_auto`, la ruta de M1 (ranura R3
  sub 0, después de R2 y antes de R3 sub 1). C6 ya toma R3 X del estudiante, así que el orden se mantiene.
- **Esquema de prueba** (desviaciones que hay que documentar):
  - `organizations.student_onboarding_mode`;
  - `class_join_codes.max_uses`;
  - derecho `max_students` de la organización: una columna en la PoC, no las cuatro tablas de planes;
  - estado `pending` en `memberships`. Lo exige `code_with_approval`; hoy la PoC usa `suspended` + perfil `pending` para B5 (D-4).

### 7.3 Conjunto de cambios propuesto para el siguiente commit de código (un solo conjunto y una sola batería)

1. Las reglas de D5 según tus decisiones, con la clave de capacidad.
2. H24 (privacidad de C7), H25 (V10 y comprobación del profesor en C1/C4) y H26 (C4 sin `OK` vacío).
3. R-2: `ENROLLMENT_INVALID` → `INVALID_STATE_TRANSITION` en C8.
4. Lo que decidas en R-1 (unicidad por rol).
5. Las pruebas del §8.

### 7.4 Decisiones nuevas surgidas en este cierre

- **R-1. Unicidad de la membresía. Es una desviación no documentada, introducida en v0.3.6 (K-2), no en v0.3.7.**
  - v0.2 §3.4 permite varias membresías del mismo usuario en una organización, una por rol: clave única
    `(organization_id, user_id, role)`, «cambiar de rol crea otra fila».
  - La PoC impone **una sola membresía viva por (organización, usuario)**: ranura R3 sub 0, índice parcial y V7. Sobre esa base
    se aprobó `ROLE_MISMATCH` (D5 de v0.3.7).
  - Opciones:
    - **(a)** Adoptar la regla de v0.2: ranura, índice y V7 por (org, usuario, rol). M1 crea otra membresía en vez de
      `ROLE_MISMATCH`, y E8a tendría que tratar varias membresías del mismo usuario. Cambia el protocolo.
    - **(b)** Mantener la restricción de la PoC y registrarla como cambio de especificación.
  - Sin tu decisión no la cambio.
- **R-2.** `ENROLLMENT_INVALID` → `INVALID_STATE_TRANSITION` (alinear C8 con el maestro).
- **R-3.** Mapear los códigos internos de M1 y TURN_END (`PROFILE_INVALID`, `ROLE_MISMATCH`, `NOT_RESERVED`, `CLASS_INVALID`) en
  las funciones que los llaman, según el §3.2.

## 8. Pruebas adicionales necesarias

| Id | Qué demuestra | Tipo | Mutación que debe detectarse |
|---|---|---|---|
| T-CAP-1 | **Última plaza:** dos altas de estudiantes distintos en **clases distintas** de la misma organización con recuento = límite − 1 → una pasa y otra `ENTITLEMENT_LIMIT`; recuento final = límite | A/B (espera en la clave de capacidad) + carrera ×10.000 | Sin la clave de capacidad → recuento > límite (V11) |
| T-CAP-2 | Las mismas altas en la **misma** clase | A/B + carrera | Ídem |
| T-CAP-3 | Idempotencia con la capacidad completa: `ALREADY_*` sigue siendo éxito | Secuencial | — |
| T-CAP-4 | Baja (E8a o UNENROLL) concurrente con un alta al límite: nunca hay exceso; el rechazo conservador queda documentado | A/B + carrera | — |
| T-CAP-5 | Límite no definido → resultado de D5-b | Secuencial | — |
| V11 | **Invariante nueva:** recuento de la organización ≤ `max_students` | En todas las etapas que comprueban V1–V10 | — |
| T-USE-1 | **Último uso:** dos C6 de estudiantes distintos con `use_count = max_uses − 1` → un `OK`, otro `CODE_INVALID`; `use_count = max_uses` | A/B (espera en R6) + carrera | Leer `use_count` antes de R6, o sin R6 → `use_count > max_uses` |
| T-USE-2 | Reactivación que gasta el último uso, y reactivación con el código agotado | Secuencial + A/B | — |
| T-USE-3 | Ya inscrito con el código agotado → resultado de D5-c; `use_count` no cambia | Secuencial | — |
| T-USE-4 | `max_uses` nulo = ilimitado | Secuencial | — |
| T-MODE-1..3 | `invite_only` sin membresía → `CODE_INVALID`; `code_with_approval` → membresía e inscripción `pending`; `code_auto` → `active` con capacidad | Secuencial | — |
| T-MODE-4 | Cambio de modo (R1 X) concurrente con un canje (R1 C) | A/B | C6 sin R1 → falta el bloqueo esperado |
| T-ACT-1 | B3 con la clase archivada → resultado de D5-d; invitación sin consumir | Secuencial | — |
| T-ACT-2 | C3 (archivar o desarchivar, R4 X) concurrente con B3 y con B7 (R4 C) | A/B + carrera | — |
| T-ORG-1 | B3 y C6 con la organización suspendida → `ORG_UNAVAILABLE` | Secuencial | — |
| V5 en la mezcla | Comprobación del resultado de cada E8a (§4) | Mezcla | Control negativo: un E8a falsificado que devuelve `ANONYMIZED` sin anonimizar debe detectarse |
| B7 y M1 (§5) | B7: idempotencia; estado completo tras `PROMOTED`; reactivación frente a E8a y frente a C7. M1: `ALREADY_MEMBER/PROMOTED`; `REACTIVATED/{CREATED, PROMOTED, ALREADY_ENROLLED}` con estado final; clase archivada, organización suspendida o `suspended` con membresía existente; M1 `klass` frente a UNENROLL y frente a C7 | Secuencial (V-I) + A/B y carrera (V-R) | MUT-R1 y MUT-R2 deben seguir detectándose |
| H24–H26 | C7: inexistente = ajena (`NOT_FOUND`); V10 (profesor de otra organización) con control negativo; C4 sin `OK` vacío | Secuencial + INT-19 | Control negativo de V10 |
| Coste | Rendimiento de altas por organización con la clave de capacidad (etapa `cost`) e inanición de E8a y C3 sin cambios (C9-7) | Medición | — |

## 9. Limitaciones restantes

- **Alcance:** todo lo anterior es PostgreSQL 16.15 local, con operaciones **de prueba**. Supabase, RLS, roles, pooler, Edge
  Functions y las funciones reales no están validados.
- **Historial (D4):** una secuencia retirada → reactivación → retirada pierde la retirada anterior en el modelo de la PoC. La PoC
  no tiene `audit_events` y **no afirma tener esa trazabilidad**.
  - **Requisito obligatorio de producción:** `audit_events` debe conservar cada retirada, reactivación, promoción, alta y
    aprobación de inscripciones y membresías. Los eventos que hacen falta son los del §3.1 (`enrollment.reactivated` es nuevo).
- **V5 no se comprueba en la mezcla** (§4).
- **Huecos de cobertura de B7 y M1** (§5).
- **D5 sin implementar:** no hay capacidad, ni `max_uses`, ni modos, ni clase u organización activa en B3. Una batería verde
  **no dice nada** de las carreras por la última plaza o el último uso.
- **Desviaciones abiertas:** R-1 (unicidad por rol) y H24–H26.
- **Operaciones que no están modeladas:** B5, B8, A4 y los cambios de modo u organización.
  - B5 y B8 escriben perfiles; cuando existan deben tomar R2 X.
  - La extensión de `expires_at` en `start_provider_attempt` tampoco está modelada.
- **Evidencia sin versionar:** `results/` no está en git. La integridad depende de los manifiestos SHA-256.

## 10. Recomendación del siguiente gate

**v0.3.7 queda cerrada** con este alcance: el consolidado de `9f20376` es APROBADO (local), V-P está aprobado en dos pasadas sobre
`a1a2e05`, y las limitaciones de los §4, §5 y §9 quedan declaradas.

**No recomiendo** empezar todavía la validación de las funciones reales en Supabase. Lo propongo en este orden:

1. **Gate v0.3.8 (PoC local):** tus decisiones D5-a a D5-d y R-1 a R-3, después el conjunto de cambios del §7.3 y las pruebas del
   §8.
   - **Qué hay que repetir y por qué:** cambian operaciones (C6, B3, B7, C7, C8, M1, C1, C4), el esquema de prueba y el protocolo
     (clave de capacidad y, según R-1, la ranura).
   - Como el consolidado exige que **todas** las etapas procedan del mismo commit, hay que repetir **la batería completa** (A–D,
     dos pasadas) y las herramientas posteriores (D1b con las rutas nuevas, D6 y el análisis estático).
   - No se reutiliza evidencia de `9f20376` ni de `a1a2e05` para validar el cambio nuevo.
2. **Gate de entrada a Supabase**, cuando v0.3.8 esté aprobada (local):
   - definir qué se valida allí: funciones SQL reales (no el arnés), bloqueos de aviso a través del pooler (modo transacción),
     `SECURITY DEFINER` y RLS, latencia y C9-7 con conexiones reales;
   - definir qué evidencia cuenta;
   - cómo se distingue de esta PoC.

Si prefieres no modelar D5 en la PoC y llevarlo directamente a las funciones reales, la alternativa es aceptarlo como **riesgo
abierto** del gate de Supabase, con las pruebas T-CAP y T-USE obligatorias allí. No lo recomiendo: la carrera por la última plaza
es justo el tipo de defecto que esta PoC sí detecta bien.
