# Auditoría de DR5-1, DR5-2 y DR5-3 (`DISENO_v038.md`, revisión 5)

**Material revisado** (solo lectura; repositorio sin modificar):

- la revisión 5 completa (`scratchpad/v038r5/DISENO_v038.md`);
- el código del commit base `bbfeaee`: `sql/schema.sql`, `sql/guard_advisory.sql`, `pocg/ops.py`, `pocg/db.py`;
- el maestro v0.3 (C6).

Las citas de línea se refieren a esos ficheros.

## A. Veredicto ejecutivo

| Decisión | Veredicto | Motivo en una línea |
|---|---|---|
| **DR5-1** (`code_auto` conserva lo `pending`) | **APROBABLE CON CORRECCIONES** | El comportamiento es coherente con D1, X3, V14, DA-4 y DA-6, y la matriz no tiene superposiciones. Pero la respuesta pública `OK` es **ambigua** respecto al acceso (H-1), y faltan las pruebas de reintento (H-3) |
| **DR5-2** (G-V13a/b/c) | **APROBABLE CON CORRECCIONES** | **Dentro** de las transacciones con guardia, V13 queda garantizada, **incluido** `removed` sin anonimizar. Pero la guardia es **opcional por sesión** (`pocg.guard`), así que **no es una garantía impuesta por la base de datos** (H-4). Además, G-V13a no participa en la garantía (H-5) y faltan pruebas de `removed` y `suspended` (H-6) |
| **DR5-3** (comprobación global en B7) | **APROBABLE CON CORRECCIONES** | La consulta y el índice son correctos para detectar corrupción **previa**. La protección **concurrente** no la da la consulta, sino R2 + G-V13c, y solo en sesiones con guardia (H-7). Falta la prueba concurrente que la demuestre (H-8) |

## B. Hallazgos demostrados

### H-1 (DR5-1). `OK` en C6 no indica si hay acceso

- **Dónde:** §7.3, §2 y §16.
- **Problema:** el mismo resultado `OK` deja la inscripción `active` en U1 y U7, y `pending` en A1, A2, A4, A7 y U4. Un cliente que
  lea `OK` como «inscrito con acceso» se equivoca en cinco filas.
- **Evidencia:**
  - En toda la revisión 5 no aparece `enrollment_status`; solo `membership_status` y `membership_change` (§7.3.5, línea 441).
  - §2 y §16 no exigen ningún campo de estado en la respuesta.
- **Consecuencia:** la respuesta pública **puede interpretarse como una activación**. Es justo lo que pide descartar el punto 1.4.
  - La integridad no se rompe: F1 exige la inscripción `active`. Lo que falla es el contrato público, y el frontend no tiene una
    regla que lo resuelva.
- **Corrección:** en C6, `enrollment_status` y `membership_status` son **obligatorios** en todo resultado T e I.
  - Regla pública: hay acceso a la clase si y solo si los dos valen `active`.
  - La postcondición de §16 comprueba que los dos campos coinciden con la base de datos.
  - **Alternativa:** códigos de resultado distintos (por ejemplo `REQUESTED` frente a `ENROLLED`), en línea con los eventos del
    maestro `enrollment.requested` / `enrollment.created`. La elección es tuya; recomiendo los campos obligatorios, porque no cambian
    los códigos ya aprobados.

### H-2 (DR5-1). N3 repite filas que ya existen

- **Dónde:** §7.3.5, fila N3 (línea 438).
- **Problema:** N3 («agotado») tiene el mismo resultado que I5, A14 y U14, y remite a ellas. No es una combinación nueva.
- **Consecuencia:** el recuento «44 + 4 N» infla la cobertura, algo que pediste evitar.
- **Corrección:**
  - Eliminar N3 o marcarla como alias que no cuenta.
  - N1, N2 y N4 se mantienen: son condiciones que ninguna fila expresa (NULL con un recuento alto, último uso, límite al aplicar
    filas que no aumentan el recuento).

### H-3 (DR5-1). No hay pruebas de reintento de C6

- **Dónde:** §22.2.
- **Problema:**
  - No hay ningún caso secuencial que repita C6 después de un éxito.
  - La revisión 5 no menciona reintentos de C6 (las únicas apariciones de «reintento» son de B5 y B7).
- **Consecuencia:** pediste comprobar que los reintentos no gastan usos ni cambian la capacidad, y eso **no está probado**.
- **Corrección:** añadir `I-C6-retry-*` con estas parejas; en cada una, el segundo resultado es I, con Δuso = 0 y Δcap = 0:
  - I1→I3, A1→A6, A2→A6, A7→A9;
  - U1→U10, U2→U6, U4→U6, U7→U10, U8→U9.

### H-4 (DR5-2). La guardia no es una garantía de la base de datos

- **Dónde:** §6.2 («Garantía formal»), §12 y §13.
- **Problema:** G-V13a/b/c se apoyan en el disparador `pocg_guard`, que **solo actúa si la sesión tiene `pocg.guard = 'on'`**.
- **Evidencia del código** (`bbfeaee`):
  - `guard_advisory.sql:26`: `IF coalesce(current_setting('pocg.guard', true), 'off') <> 'on' THEN RETURN …`;
  - `guard_advisory.sql:7`: «Limites (no son garantias del protocolo): no actua con pocg.guard <> 'on' … es una herramienta de
    prueba»;
  - `db.py:12`: solo las conexiones de operación activan la guardia.
  - `pocg.guard` es un parámetro de sesión que cualquier sesión puede cambiar; `behaviors.py:13` hace `SET LOCAL pocg.guard =
    'off'` dentro de una transacción.
- **Consecuencia:** una escritura directa (otra sesión, `psql`, una conexión de datos, o una operación que desactive la guardia)
  **salta la protección**. La revisión 5 lo reconoce en §6.2 («escrituras sin guardia… pueden crearlo»), pero presenta la regla
  como «garantía formal». Lo que garantiza es esto: **ninguna transacción con la guardia activa puede crear el estado.** No es una
  invariante impuesta por la base de datos.
- **Corrección:** separar dos mecanismos (§E-1).
  1. **Restricción permanente**, independiente de `pocg.guard`, que comprueba los **valores** (T-V13-1 y T-V13-2).
  2. **La guardia**, que sigue comprobando la **posesión de bloqueos** (R2), para la linealizabilidad de las decisiones (DA-1).
- La restricción permanente **no necesita bloqueos** para ser correcta, porque el estado del perfil es **monótono** (§C.3).

### H-5 (DR5-2). G-V13a no interviene en V13

- **Dónde:** §6.2, caso 3 de la demostración.
- **Problema:** la demostración usa G-V13a («un perfil nace `provisioned`»), pero el caso 3 queda cubierto solo por la clave
  foránea `memberships.user_id REFERENCES profiles(id)` (`schema.sql:17`): ninguna membresía puede existir antes que su perfil.
  - Un perfil que nace `active` nunca viola V13.
  - G-V13a es una regla de negocio de B5, no una pieza de la garantía.
- **Consecuencia:** la demostración atribuye la garantía a una regla que no la sostiene. No es un hueco, sino una justificación
  incorrecta. Si G-V13a pasara a ser permanente, además rompería los fixtures que insertan perfiles `active` directamente.
- **Corrección:**
  - reescribir el caso 3 apoyándolo en la clave foránea;
  - G-V13a se queda **solo en la guardia**, como regla de B5;
  - la restricción permanente usa T-V13-1 (nada vuelve a `provisioned`) y T-V13-2.

### H-6 (DR5-2). Las pruebas de G-V13c solo cubren `active`

- **Dónde:** §6.2 («Pruebas de la guardia») y §22.2 (COV-guard «G-V13c (×2)»).
- **Problema:** las dos pruebas de G-V13c son INSERT `active` y UPDATE `pending` → `active`. No se prueba:
  - UPDATE `pending` → **`removed` sin anonimizar** ni → **`suspended`**;
  - INSERT `suspended` o `removed`.
- **Respuesta a tu duda:** el predicado de G-V13c **sí** cubre `removed`. La condición es `NEW.status <> 'pending'`, no
  `IN ('active','suspended')`, así que todo estado vivo distinto de `pending` dispara la regla (§C.1).
- **Consecuencia:** cubrir `removed` está **demostrado por el predicado**, pero **no probado**. Una implementación que escribiera
  `IN ('active','suspended')` pasaría las cuatro pruebas actuales.
- **Corrección:** COV-guard añade UPDATE `pending` → `removed` con `anonymized_at` nulo, UPDATE `pending` → `suspended`, INSERT
  `removed` e INSERT `suspended` para un perfil `provisioned`; todas → PX001. Las mismas cuatro para T-V13-2 en una sesión **sin**
  guardia.

### H-7 (DR5-3). La comprobación global solo detecta corrupción previa

- **Dónde:** §6.2 («Comprobación defensiva…», fila «Bloqueos»).
- **Problema:** la revisión 5 dice que, «bajo la guardia», ninguna transacción concurrente puede crear la fila. Eso es cierto, pero
  la protección la dan R2 + G-V13c, **no la consulta**.
  - Una sesión **sin guardia** puede insertar una membresía `active` de P mientras B7 retiene R2 X.
  - La consulta de B7 (READ COMMITTED, una instantánea por sentencia) **no ve** filas sin confirmar.
  - B7 activa el perfil; el estado final cumple V13, porque el perfil queda `active`.
  - Pero entre el COMMIT del intruso y el de B7 hay una ventana en la que **V13 se viola**. Si B7 se deshace, la violación queda
    **permanente** y sin detectar.
- **Consecuencia:** la respuesta a tu pregunta central, sin la corrección de H-4, es: **sí, puede ocurrir con un escritor sin
  guardia.** Con un escritor con guardia, no. Con T-V13-2 (H-4), **no puede ocurrir con ningún escritor** (§C.4, intercalado
  I-5).
- **Corrección:** con T-V13-2, el texto de §6.2 debe decir que la consulta de B7 **solo** detecta corrupción previa, y que la
  protección concurrente es T-V13-2 (cualquier sesión) más R2 + G-V13c (linealizabilidad en las sesiones con guardia).

### H-8 (DR5-3 y DR5-2). La protección concurrente no tiene prueba

- **Dónde:** §10 (R-C8-B7), §13 y §22.
- **Problema:**
  - `I-B7-V13-global` es **secuencial** y solo prueba la corrupción previa.
  - MUT-V13-C8P aparece «con y sin guardia», sin escenario concreto. **No** está asociada a R-C8-B7 (líneas 234, 731, 948, 976).
  - Ninguna prueba ejecuta un escritor concurrente que intente introducir la membresía mientras B7 está en curso.
- **Consecuencia:** la corrección concurrente de V13 **no está demostrada por ninguna prueba**. Una prueba secuencial no sirve
  como evidencia de concurrencia.
- **Corrección:** ver §D.

### H-9 (DR5-2). El nivel de aislamiento no está fijado

- **Dónde:** §6.2, línea 206; §7.4.
- **Problema:** el diseño invoca READ COMMITTED en dos argumentos, pero no lo fija como requisito global. El código sí lo hace
  (`ops.py:205` `BEGIN ISOLATION LEVEL READ COMMITTED`; `db.py:10` `default_transaction_isolation=read committed`).
- **Consecuencia:**
  - El patrón de todo el protocolo («leer después de adquirir el bloqueo») **falla con REPEATABLE READ**: la instantánea se fija en
    la primera sentencia de la transacción, que en B7 y C6 es un descubrimiento **anterior** a los bloqueos. Así, C6 podría aplicar
    un modo obsoleto y C8 podría rechazar con un perfil obsoleto.
  - V13 en sí **no** se rompe con REPEATABLE READ (§C.3), pero la linealizabilidad de las decisiones sí.
- **Corrección:**
  - Requisito explícito: todas las transacciones de operación usan READ COMMITTED.
  - La comprobación previa al commit (§16) verifica `transaction_isolation = 'read committed'`.
  - Debe constar como requisito para el gate de Supabase.

### H-10 (DR5-2, menor). G-V13c se dispara aunque no cambie el estado

- **Dónde:** §12, G-V13c.
- **Problema:** la regla se evalúa en **todo** UPDATE cuyo `NEW` esté vivo y no `pending`, aunque el estado no cambie.
  - Hoy no hay ninguna escritura así (solo M1, B7, C8 y E8a actualizan membresías, y E8a siempre anonimiza: `ops.py:312,325`).
  - En el futuro obligaría a tomar R2 para cualquier cambio de otra columna de una membresía activa.
- **Corrección:** opcional. Limitar la parte de la **guardia** a las transiciones **hacia** el conjunto prohibido (INSERT, o UPDATE
  con `OLD.status = 'pending'`). T-V13-2 (permanente) puede quedar como está, porque solo lee.

## C. Demostraciones

### C.1 Definición exacta y clasificación de estados

**V13 en el diseño** (§1, línea 66): «un perfil `provisioned` solo tiene membresías **vivas** (sin anonimizar) en estado
`pending`».

- **Consulta de comprobación:** `account_status = 'provisioned'` ∧ ∃ M: `M.user_id = P`, `M.anonymized_at IS NULL`,
  `M.status <> 'pending'`.

**Tres conceptos que hay que distinguir:**

- **Membresía no anonimizada** ≡ `anonymized_at IS NULL`. Es la definición de «viva» que usa el diseño (V7, el índice único y
  V13).
- **Membresía no `pending`** ≡ `status <> 'pending'`.
- **Membresía viva no `pending`** ≡ la conjunción de las dos. Es lo que prohíbe V13 con el perfil `provisioned`, y la condición de
  G-V13c.

**Estados contemplados:**

| Estado | Con perfil `provisioned`, ¿V13 lo permite? | ¿Viva? | ¿Lo cubre G-V13c (o T-V13-2)? | ¿Quién lo crea o cambia en la PoC? |
|---|---|---|---|---|
| `pending`, sin anonimizar | **Permitido** | Sí | No aplica (`status = 'pending'`) | B5 (INSERT), M1 (`target pending`), C6 A1–A3/U2/U3 |
| `active`, sin anonimizar | **Prohibido** | Sí | **Sí** | M1 (`target active`), C6 U1, B7, C8 |
| `suspended`, sin anonimizar | **Prohibido** | Sí | **Sí** | **Ninguna operación** (A4 no modelada); solo fixtures sin guardia |
| `removed`, sin anonimizar | **Prohibido** | Sí | **Sí** (`'removed' <> 'pending'`) | **Ninguna operación**: E8a siempre escribe `removed` **junto con** `anonymized_at` en un solo UPDATE (`ops.py:312,325`). Solo fixtures sin guardia |
| `removed`, anonimizada | Permitido (no es viva) | No | No aplica (`anonymized_at` no nulo) | E8a |
| Cualquier estado con `user_id` nulo | Fuera de V13 (no hay perfil) | — | No aplica | Fixtures (S2, S3) |
| «`deferred`» | **No es un estado de membresía**: es un resultado de E8a (`DEFERRED(motivo)`), que no escribe nada | — | — | — |
| Otros | El CHECK de `memberships.status` solo admite `pending`/`active`/`suspended`/`removed` (X1) | — | — | — |

### C.2 Todos los caminos de escritura de membresías y perfiles

| Camino | Operación | Escritura | Guardia (sesión con `pocg.guard = on`) | Restricción permanente propuesta | ¿Puede saltarse? |
|---|---|---|---|---|---|
| Creación `pending` | B5, M1, C6 (A1) | INSERT `pending` | Ranura, R3 X y R1² X; G-V13c no aplica | T-V13-2 no aplica | — |
| Creación `active` | C6 U1 (núcleo M1), M1 | INSERT `active` | G-V13c: R2 poseído + perfil no `provisioned` | T-V13-2 | Sin T-V13-2: sí, desde una sesión sin guardia |
| Activación | B7, C8 | UPDATE `pending` → `active` | G-V13c | T-V13-2 | Ídem |
| Reactivación | M1, C6 A2/A3/U2/U3 | UPDATE `removed`/`suspended` → `active`/`pending` | G-V13c si el destino es `active`; R1² X | T-V13-2 si el destino es `active` | Ídem |
| Suspensión | Ninguna | (UPDATE → `suspended`) | G-V13c (`suspended` ≠ `pending`) | T-V13-2 | Ídem |
| Retirada sin anonimizar | Ninguna | (UPDATE → `removed`, `anonymized_at` nulo) | G-V13c | T-V13-2 | Ídem |
| Anonimización | E8a | UPDATE → `removed` + `anonymized_at` | G-V13c no aplica (no viva) | No aplica | — |
| Perfil: creación | B5 | INSERT | R2 X + G-V13a | (No hace falta para V13: H-5) | — |
| Perfil: activación | B7 | UPDATE `provisioned` → `active` | R2 X + G-V13b | T-V13-1 lo permite | — |
| Perfil: vuelta a `provisioned` | Ninguna | UPDATE → `provisioned` | G-V13b | **T-V13-1** | Sin T-V13-1: sí, sin guardia |
| Perfil: borrado | Ninguna | DELETE | La guardia deniega DELETE | La clave foránea NO ACTION impide borrar un perfil con membresías, **también sin guardia** | No, mientras tenga membresías |
| Auxiliares (ORG_UPDATE, REVOKE_*) | — | No escriben membresías ni perfiles | — | — | — |
| Fixtures e INT-19 | Arnés | Cualquiera | No actúa | Con T-V13-*: solo con `session_replication_role = replica` explícito | Sí, **a propósito** y de forma explícita |

**Respuestas a 2.2:**

1. **¿Puede una membresía `removed` sin anonimizar crearse o permanecer con un perfil `provisioned`?**
   - **Crearse:** con guardia, no (G-V13c); sin guardia, sí, hoy (H-4); con T-V13-2, no.
   - **Permanecer:** solo si se creó así, porque el perfil no puede volver a `provisioned` (G-V13b, y T-V13-1).
2. **Mecanismo:** el predicado `NEW.anonymized_at IS NULL AND NEW.status <> 'pending'` con la lectura del perfil en el disparador.
3. **¿Controla también las transiciones que no crean filas?** Sí: G-V13c actúa en UPDATE además de INSERT.
4. **¿Puede una escritura directa saltarse la protección?** **Sí**, con la guardia sola (H-4). No, con T-V13-1/2, salvo `replica`,
   DDL o privilegios de superusuario, que quedan fuera del modelo.
5. **¿Adquiere la guardia R2?** **No.** `pocg_has_key` (`guard_advisory.sql:10-16`) **comprueba** en `pg_locks` que el backend
   propio **ya posee** la clave (`pid = pg_backend_pid() … AND granted`); no la adquiere. Si falta → PX001.

### C.3 Por qué T-V13-2 no necesita bloqueos (monotonía)

Con T-V13-1, el estado del perfil solo puede ir de `provisioned` a `active` y nunca al revés. Por tanto, cuando T-V13-2 lee el
perfil de `NEW.user_id`:

| Lectura | Situación real | Consecuencia |
|---|---|---|
| `active` | Es definitivo: no puede volver a `provisioned` | Permitir es correcto |
| `provisioned` | Puede estar ya activado por una transacción sin confirmar o confirmada después de la instantánea | Rechazar es **conservador**: nunca permite un estado prohibido; como mucho rechaza de más |
| Sin fila | La clave foránea (que espera a la transacción que inserta) lo impide al confirmar | La regla debe **fallar cerrada** si no encuentra el perfil |

- **READ COMMITTED:** lee lo último confirmado en la sentencia; la monotonía basta.
- **REPEATABLE READ:** puede leer una instantánea antigua. Solo puede ver un `provisioned` obsoleto (rechazo conservador), nunca un
  `active` falso. **V13 se mantiene con los dos niveles**, pero el protocolo en conjunto exige READ COMMITTED (H-9).

### C.4 Intercalados

**Notación:** en READ COMMITTED; bloqueos de aviso de transacción, que se liberan al COMMIT. «Guardia» = sesión con
`pocg.guard = on`.

**I-1: activar el perfil (B7) mientras otra transacción activa una membresía de P (C8 sobre S1, R-C8-B7).**

- **Orden de bloqueos:**
  - B7: R1 C (organización de S2) → R2 X P → R3 X S2 → …
  - C8: R2 C P → R3 X S1 → R4 C → R7 X.
  - El conflicto está en R2 P (X frente a C). No hay ningún otro conflicto: S1 ≠ S2, y las organizaciones son distintas.
- **C8 primero:** C8 retiene R2 C y lee P `provisioned` → C8-3 `INVALID_STATE_TRANSITION`, sin escribir. Si estuviera mutada
  (MUT-V13-C8P) y escribiera S1 `active`, G-V13c y T-V13-2 leerían P `provisioned` → PX001. B7 espera en R2 X hasta el COMMIT de C8
  y después activa. **Final:** P `active`, S1 `pending`, S2 `active` → V13 ✓.
- **B7 primero:** C8 espera en R2 C. B7 escribe P `active` y **después** S2 `active` (orden de §12; G-V13c ve su propio perfil
  `active`) y confirma. C8 obtiene R2 C, lee `active` (sentencia nueva) → C8-2 `OK`. **Final:** todo `active` → V13 ✓.
- **Ciclo:** no hay. C8 no toma R1, y B7 toma R1 antes de R2. Las dos son ascendentes, y la única clave común es R2 P.

**I-2: retirar una membresía mientras se activa el perfil.**

- **Única retirada real: E8a** (anonimiza). E8a: R3 X S → R4 C → R6 X → R7 X. B7: R1 C → R2 X → R3 X S → …
- Sobre la **misma** S, el conflicto es R3 X:
  - **E8a primero:** S queda anonimizada → B7-17b `INVITATION_INVALID`.
  - **B7 primero:** S y P quedan `active`; E8a aplica sus reglas.
- Ninguna escritura deja una membresía **viva** no `pending` con P `provisioned`. **V13 ✓.**
- **Retirada sin anonimizar** (A4 futura, o una mutación) con P `provisioned`: G-V13c / T-V13-2 la rechazan. Si ocurre después del
  COMMIT de B7, P ya está `active` y no hay violación.
- **Ciclo:** no hay. B7 toma R2 antes de R3, y E8a no toma R2.

**I-3: reactivar una membresía (M1 `removed` → `active`) mientras B7 modifica el perfil.**

- **Bloqueos:**
  - M1: R1 C (org A) → R1² X (si es estudiante) → R2 C P → ranura → R3 X M.
  - B7: R1 C (org B) → R2 X P → R3 X S2 (S2 ≠ M).
  - Conflicto en R2 P.
- **M1 primero:** lee P `provisioned`; `target active` exige `active` → `PROFILE_INVALID`, sin escribir. Mutado, G-V13c / T-V13-2
  → PX001.
- **B7 primero:** M1 espera en R2 C; lee `active` → `REACTIVATED`. **V13 ✓.**
- **Ciclo:** no hay. Las claves comunes son R1 (las dos en modo C, compatibles) y R2.

**I-4: crear el perfil (B5) mientras otra transacción inserta una membresía de ese perfil.**

- **Bloqueos:** B5 retiene R2 X P (nuevo). El escritor necesita R2 de P (guardia) → espera.
- **Sin guardia:** la comprobación de la clave foránea del INSERT espera a que la transacción de B5 termine.
  - Si B5 confirma, T-V13-2 lee `provisioned` → una inserción no `pending` se rechaza.
  - Si B5 se deshace, la clave foránea falla.
- **V13 ✓.**

**I-5: escritor sin guardia frente a B7 (el caso de la pregunta central de DR5-3).**

| Paso | B7 (con guardia) | W (sin guardia) |
|---|---|---|
| 1 | R1 C → R2 X P → … → HOLD | |
| 2 | Comprobación global (instantánea de la sentencia): no ve nada | `INSERT memberships (P, active)`; no toma R2 porque la guardia no actúa |
| 3 | | **Sin T-V13-2:** se inserta; COMMIT → **V13 violada** (P sigue `provisioned`) |
| 4 | UPDATE P → `active`; UPDATE S → `active`; COMMIT → V13 se restablece | |
| 4′ | Si B7 se deshace → **la violación queda permanente** | |
| 3* | | **Con T-V13-2:** lee P `provisioned` (la escritura de B7 no está confirmada) → **rechazo** |

Conclusión: **con la guardia sola, no hay garantía**. Con T-V13-2, sí.

### C.5 DR5-3: consulta, índice y orden de B7

| Elemento | Texto exacto (§6.2) | Comprobación |
|---|---|---|
| Consulta | `SELECT 1 FROM memberships WHERE user_id = P AND anonymized_at IS NULL AND status <> 'pending' AND id <> S LIMIT 1` | **Incluye `removed` sin anonimizar**, `active` y `suspended`, todas las organizaciones y todos los roles. Excluye S, que el paso 4 trata (B7-20 incluye `removed` sin anonimizar desde la revisión 5). ✓ |
| Índice | `memberships (user_id) WHERE anonymized_at IS NULL` | El predicado de la consulta **implica** el del índice (`anonymized_at IS NULL` está en el WHERE), así que el planificador **puede** usarlo; los demás filtros se aplican después. Que lo use **depende de las estadísticas**: con las tablas pequeñas de la PoC es probable un recorrido secuencial. **No hay que afirmar que está optimizado.** El único índice actual con `user_id` es `(organization_id, user_id)` (`schema.sql:85`), que no sirve para buscar solo por `user_id` |

**Orden real de B7:**

1. Descubrimiento sin bloqueo (organización de S; columna inmutable).
2. R1 C de la organización.
3. **R2 X P.**
4. R3 X S → R4 C K → R6 X I → R7 X (K, S).
5. HOLD.
6. Validaciones 1–4.
7. **Comprobación global (paso 5).**
8. V14 (paso 6).
9. Escrituras: P → S → I → inscripción.
10. Resultado y COMMIT.

Es ascendente (R1 < R2 < R3 < R4 < R6 < R7) y coincide con §12. La comprobación global ocurre con R2 X retenido; solo los
escritores **con guardia** quedan excluidos por R2 (I-5).

## D. Pruebas

| Comportamiento | Prueba existente que sí cubre | Prueba existente que cubre solo en parte | Prueba nueva necesaria |
|---|---|---|---|
| C6 por modo (44 filas) | G1–G6, I1–I6, A1–A16, U1–U16 (§22.2) | N3 (duplicada, H-2) | — |
| Respuesta de C6 sin ambigüedad de acceso | — | Postcondición de §16 (no compara campos de respuesta) | Comprobar `enrollment_status`/`membership_status` en cada fila T/I (H-1) |
| Reintentos de C6 | — | — | **`I-C6-retry-*`** (H-3) |
| `code_auto` no promueve | MUT-C6-AUTO-PROMOTE (U4, U6); R-C6-AUTO-C8 | — | — |
| G-V13c con `active` | COV-guard ×2 | — | — |
| **G-V13c con `removed` sin anonimizar y `suspended`** | — | — | **COV-guard ×4** (H-6) |
| **Restricción permanente T-V13-1/2** | — | — | **INT-V13-perm:** las mismas escrituras en una sesión **sin** guardia → rechazo; y la inyección de corrupción solo con `replica` explícito |
| Corrupción previa en B7 | `I-B7-V13-global` + MUT-B7-NOGLOBAL. Datos: P `provisioned`, S1 `pending` (con invitación), S2 `active` u otra variante `suspended` en otra organización, escritos sin guardia. B7 sobre S1 debe dar `INTERNAL` sin escrituras. Con la mutación, B7 omite el paso 5, escribe P → `active` y S1 → `active` (la guardia lo permite, porque ve su propio P `active`) y devuelve `OK` → la prueba falla por el resultado y por la categoría (E con escrituras). **Sí detecta** | Con T-V13-2, la preparación necesita `replica` | Ajuste de la preparación |
| **Protección concurrente de V13 (escritor con guardia)** | — | R-C8-B7 existe, pero **sin** MUT-V13-C8P asociada | **Ejecutar MUT-V13-C8P en las celdas de R-C8-B7** (A, B y carrera), con guardia (PX001 en el orden A) y sin guardia (V13 después del commit de C8 en el orden A) |
| **Protección concurrente de V13 (escritor sin guardia)** | — | — | **R-B7-UNGUARDED:** B7 retiene R2 X en HOLD; una sesión **sin** guardia inserta una membresía `active` de P → con T-V13-2, rechazo; con la mutación «T-V13-2 desactivada», V13 violada después del commit del intruso. Es la evidencia de C.4 I-5 |
| Aislamiento | Los comportamientos de C1 comprueban la semántica de READ COMMITTED (`behaviors.py:83-89`) | La comprobación previa al commit no verifica el aislamiento | Comprobar `transaction_isolation` en la comprobación previa al commit (H-9) |

**Una prueba secuencial no cuenta como concurrente.** Hoy la corrección concurrente de V13 **no está probada** (H-8).

## E. Cambios propuestos en el diseño (para revisión; no aplicados)

| # | Secciones | Cambio |
|---|---|---|
| E-1 | §1, §6.2, §12, §13, §18, §19.4 | Añadir una **restricción permanente**, independiente de `pocg.guard` (disparador del esquema, no de la guardia): **T-V13-1** (`profiles` UPDATE hacia `provisioned` → error) y **T-V13-2** (`memberships` INSERT/UPDATE con `user_id` no nulo, `anonymized_at` nulo y `status <> 'pending'` cuando el perfil está `provisioned` o no existe → error). Sin bloqueos (monotonía, §C.3). La guardia conserva G-V13a (regla de B5), G-V13b y la parte de G-V13c que exige poseer R2 (linealizabilidad, DA-1). La corrupción de prueba se inyecta solo con `SET session_replication_role = replica`, de forma explícita y registrada |
| E-2 | §6.2 | Reescribir la demostración: el caso 3 se apoya en la clave foránea (H-5); separar «garantía de V13» (T-V13-1/2, cualquier sesión) de «linealizabilidad de las decisiones» (R2 + guardia); añadir los intercalados I-1 a I-5 |
| E-3 | §6.2 (DR5-3) | La comprobación global **solo** detecta corrupción previa; la protección concurrente es la de E-1. El índice «puede servir» la consulta; no se afirma que la optimice |
| E-4 | §7.3, §2, §16 | `enrollment_status` y `membership_status` obligatorios en todo resultado T/I de C6; regla pública de acceso (H-1). O bien códigos distintos (decisión tuya) |
| E-5 | §7.3.5 | N3 pasa a ser alias o se elimina; el recuento pasa a 44 filas + 3 variantes (H-2) |
| E-6 | §22.2 | `I-C6-retry-*` (H-3); COV-guard ×4 (H-6); INT-V13-perm (E-1) |
| E-7 | §22.1 | MUT-V13-C8P en las celdas de R-C8-B7; **R-B7-UNGUARDED** con su mutación (H-8) |
| E-8 | §0 o §12, §16, §19.4 | **Requisito:** READ COMMITTED en toda transacción de operación, verificado antes del commit; es un requisito para el gate de Supabase (H-9) |
| E-9 | §12 (opcional) | Limitar la parte de G-V13c de la guardia a las transiciones hacia el conjunto prohibido (H-10) |

**Ninguno de estos cambios reabre DA-1 a DA-7, ni D1, X3, V13 o V14.** E-1 **refuerza** V13 sin relajarla.

## F. Decisión final

1. **¿Se pueden aprobar DR5-1, DR5-2 y DR5-3?** **No tal como están.** Las tres son **aprobables con correcciones**:
   - DR5-1 con E-4, E-5 y E-6;
   - DR5-2 con E-1, E-2, E-6 y E-8;
   - DR5-3 con E-3 y E-7.

   El comportamiento de fondo de DR5-1 (no promover lo `pending`) y el predicado de G-V13c (que **sí** cubre `removed` sin
   anonimizar) son correctos.
2. **¿La revisión 5 es un diseño cerrado?** **No.**
   - H-4 (la garantía de V13 depende de que la sesión active la guardia) y H-8 (la protección concurrente sin probar) son
     defectos del diseño, no de redacción.
   - H-1 deja un contrato público ambiguo.
3. **¿Puede empezar la implementación de v0.3.8?** **No.** Primero hay que incorporar E-1 a E-8 (E-9 es opcional) en una
   revisión 6 y revisarla.
