# Enmienda a DISENO_v038 (revisión 7) para la etapa 4c

- **Fecha:** 2026-12-19.
- **Origen:**
  - la decisión de producto de Ignacio del 2026-12-18 (capacidad por clase con paquetes de plazas; respuestas 1, 2 y 5 en
    `DECISIONES_v038.md`);
  - lo que ya estaba aprobado para la 4c: R-1, B5 y V14.
- **Qué hace esta enmienda:**
  - sustituye el §9 (capacidad por organización);
  - ajusta el §4 (B5), el §7.2 paso 7, el §7.3.5 (N4) y el §11.1 (M1);
  - añade el candado permanente de V14, la operación CANCEL_PENDING y los paquetes de plazas.
- **Lo que no cambia:** el resto de la revisión 7.
- **Autoría técnica:** Ignacio delegó en Claude los detalles técnicos ("ahí sí lo que digas"). Las decisiones de producto son
  suyas y están citadas.

## E1. Membresías por rol (R-1, sin cambios de fondo respecto al §3)

- Índice único `(organization_id, user_id, role)` entre las membresías vivas (`anonymized_at IS NULL`). Sustituye a
  `(organization_id, user_id)`.
- Ranura `pocg_akey_slot(org, usuario, rol)`. La guardia la exige para el rol de la fila que se escribe.
- V7 por rol: como mucho una viva por `(organización, usuario, rol)`.
- Desaparece `ROLE_MISMATCH`:
  - M1 busca la viva **del rol pedido**;
  - C6 busca la viva **de rol estudiante**.
  - Por tanto, un profesor de la organización que canjea un código ya no recibe `CODE_INVALID (other_role)`: se le trata como
    a cualquier usuario sin membresía de estudiante (filas I6, A1 y U1 según el modo).
- E8a, B7 y C8 siguen tocando solo la membresía indicada por id.

## E2. Capacidad por clase (sustituye al §9)

**Decisión de producto (Ignacio):** límite por clase, ampliable con paquetes de plazas extra.

- **Límite efectivo** de una clase K en el instante t:
  `classes.seat_base + Σ seats` de los paquetes de K con `status = 'active'` y (`expires_at IS NULL` o `expires_at > t`).
  - `seat_base` es una columna de `classes`. En la PoC es inmutable: la guardia la congela, porque todavía no hay plan que la
    cambie (respuesta 3 pendiente).
  - Con `seat_base` nulo, la clase no tiene límite configurado → `INTERNAL (entitlement_not_configured)`, como la antigua A16.
- **Recuento** de K: inscripciones de K con `status IN ('active','pending')`.
  - Respuesta 1 de Ignacio: **un pendiente ocupa plaza**.
- **Clave de capacidad:** `R4² = pocg_akey(4, 2, K)`, en modo X. Va justo después de R4 C de K y antes de R6/R7, así que respeta
  el orden global.
- **Qué transiciones consultan el límite:** solo las que **suben** el recuento. Una transición que no lo sube nunca falla por
  capacidad.

| Transición de la inscripción (K, S) | Δ | Operaciones | Consulta el límite |
|---|---|---|---|
| ∅ → pending / active | +1 | C6 (todas las filas T), C7, B3, B7, M1 con clase | Sí, bajo R4² X |
| removed → pending / active | +1 | C6 (I2, A3, A5, A8, U3, U5, U8), C7, B3, B7, M1 con clase | Sí |
| pending → active | 0 | C8, B3 (PROMOTED), B7 (PROMOTED), M1 con clase | No |
| pending / active → sin cambio (idempotente) | 0 | C6 I*, C7, B3, M1 | No |
| → removed | −1 | UNENROLL, E8a, **CANCEL_PENDING** | No (bajar nunca rompe el límite) |

- **Orden de evaluación:**
  - La comprobación va **antes de cualquier escritura** de la operación: todo o nada.
  - En C6 es el paso 7 del §7.2.
  - En B7, si la clase está llena, el perfil **no** se activa (`ENTITLEMENT_LIMIT`, sin escrituras).
  - En B3, la invitación no se consume.
- **Resultado:** `ENTITLEMENT_LIMIT` (E) con `details.key = 'class_seats'`, o `INTERNAL`. C7 y B3 añaden `ENTITLEMENT_LIMIT` a su
  contrato.
- **N4 (cambia):**
  - En la revisión 7, N4 cubría las filas T sin Δcap y las idempotentes.
  - Con capacidad por clase, toda fila T de C6 crea o reactiva una inscripción. Por tanto **N4 queda solo para las filas
    idempotentes** (I3, I4, A6, A9, A10, U6, U9, U10): al límite o con límite nulo, el resultado es el de la fila.
- **Por encima del límite** (respuesta 2 de Ignacio): si vence o se cancela un paquete y el recuento queda por encima del
  límite, nadie sale de la clase. Solo se rechazan las altas nuevas, y los mensajes al tutor se bloquean temporalmente. El
  bloqueo de mensajes es una condición de F1 y entra en la **4d**.
- **Invariante V11** (comprobable en cualquier estado, aunque esté por encima del límite):
  `recuento(K) ≤ seat_base(K) + Σ seats de TODOS los paquetes de K` (cualquier estado).
  - Se cumple siempre porque cada alta comprueba `recuento < límite(t)` bajo R4² X, el límite en t nunca supera esa suma y
    `seat_base` es inmutable.
  - Con `seat_base` nulo, V11 no se aplica a esa clase.
  - Las pruebas de concurrencia añaden la comprobación estricta: **en una clase cuyo límite no bajó, recuento ≤ límite.**
- **Guardia** (sin R4² X de K → PX001):
  - INSERT en `class_enrollments` con estado contado;
  - UPDATE de estado no contado (`removed`) a contado;
  - cualquier escritura en `class_seat_packs` de K;
  - cambio de `classes.seat_base`, que además está congelado.

## E3. Paquetes de plazas

- **Tabla `class_seat_packs`:**
  - `id`, `class_id`;
  - `seats > 0` (los valores comerciales +5, +10, +20 son de la app; la PoC acepta cualquier entero positivo);
  - `status IN ('active','cancelled')`;
  - `expires_at` (nulo = sin vencimiento).
  - Precios y cobro: fuera de la PoC.
- **ADD_SEATS(K, seats, expires_at):**
  - bloqueos: R4 C → R4² X;
  - clase inexistente → `NOT_FOUND`; clase no activa → `CLASS_INVALID`; `seats ≤ 0` → `ValueError` (error del llamador);
  - éxito: `OK` (T).
- **CANCEL_SEATS(pack):**
  - bloqueos: R4² X de su clase (la clase se descubre sin bloqueo; columna inmutable);
  - `active` → `cancelled` (`OK`); ya cancelado → `INVALID_STATE_TRANSITION`; inexistente → `NOT_FOUND`.
- **Vencimiento por tiempo:** no lo ejecuta ninguna operación; el límite se evalúa en el instante efectivo t de cada alta.
  Frontera: un paquete con `expires_at = t` ya no cuenta, igual que las invitaciones y los códigos.
- **Concurrencia:** subir o bajar el límite mientras alguien se inscribe se serializa con R4² X. Los resultados posibles son los
  de los dos órdenes en serie. Bajar el límite puede dejar la clase por encima: está permitido (E2).

## E4. CANCEL_PENDING (respuesta 1 de Ignacio: el profesor cancela ingresos pendientes)

- **Entrada:** la inscripción E de (K, S).
- **Bloqueos:** R2 C del perfil de S → R3 X de S → R4 C de K → R7 X de E. S, K y el perfil se descubren sin bloqueo
  (columnas inmutables). Hace falta R2 C porque retirar S la convierte en una membresía viva no `pending`, y G-V13c (guardia)
  y T-V13-2 (disparador permanente) exigen leer el perfil.
- **Resultados:**
  - E inexistente → `NOT_FOUND`.
  - E no `pending` → `INVALID_STATE_TRANSITION` (no se cancela a un alumno ya aceptado; para eso está UNENROLL).
  - Éxito: E → `removed` con `removal_reason = 'rejected'` (Δ −1).
    - Si S está `pending`, no le queda otra inscripción `pending`/`active` y su perfil está `active`, S → `removed` también,
      para que no quede una solicitud de membresía huérfana.
    - Si el perfil está `provisioned`, S se queda `pending`. Es una activación pendiente (B5/B7), no una solicitud por código,
      y V13 prohíbe una membresía viva no `pending` de un perfil no activo.
    - *Corrección hecha al implementar:* el primer borrador no tenía en cuenta este caso. La guardia lo rechazó (PX001) en la
      primera ejecución de pruebas.
    - Si S vuelve a canjear un código, sigue el camino normal: X3 (removed → pending).
  - `OK` (T).
- **Fuera de la PoC:** la lista "ingresos pendientes" que ve el profesor es una consulta de la app sobre las inscripciones
  `pending` de su clase.

## E5. Candado permanente de V14 (respuesta 5: decisión de Claude)

- **V14:**
  - ninguna inscripción `active` de una membresía `pending`;
  - ninguna inscripción `pending`/`active` de una membresía `removed`.
- **`sql/v14_permanent.sql`:** dos disparadores de restricción **diferidos al commit** (`DEFERRABLE INITIALLY DEFERRED`). Así no
  estorban a las operaciones que, dentro de una misma transacción, cambian primero una fila y luego la otra (B7, C8, E8a,
  CANCEL_PENDING).
  - **T-V14-1** (en `class_enrollments`, INSERT o UPDATE de estado o de membresía):
    - lee la membresía con `FOR SHARE`, que espera a una transacción que la esté cambiando y luego ve su valor confirmado;
    - rechaza con 23514 si el par viola V14.
  - **T-V14-2** (en `memberships`, UPDATE de estado): rechaza si alguna inscripción de la membresía viola V14 con el estado
    nuevo.
- **Por qué no hay hueco entre dos transacciones concurrentes sin coordinar:**
  - Para violar V14 hacen falta dos cosas a la vez: una transacción que cambia la membresía (A) y otra que da de alta o activa
    la inscripción (B).
  - Si A cambia la membresía antes de que B haga su comprobación, A tiene la fila bloqueada desde su UPDATE, así que el
    `FOR SHARE` de B espera a A y luego ve el estado nuevo. Por tanto rechaza.
  - Si B confirma antes del UPDATE de A, la comprobación de A ve la inscripción confirmada de B. Por tanto rechaza.
  - Si el `FOR SHARE` de B llega primero, el UPDATE de A espera a que B confirme. El caso queda igual que el anterior.
  - Esto se prueba sin guardia y con las dos sesiones (INT-V14-perm).
- **Independiente de `pocg.guard`.** La corrupción de V14 en pruebas solo se crea con `pocg_inject` (`replica` desactiva los
  disparadores), como la de V13 (DR6-3b). Los fixtures que hoy la crean con `pocg_fixture` pasan a inyección.

## E6. B5 (ajusta el §4)

- Con la capacidad por clase, B5 (alta de alumno aprovisionado sin clase: perfil `provisioned` + membresía `pending`) **no
  ocupa plaza**: la plaza la ocupa la inscripción. Se quitan R1² y `ENTITLEMENT_LIMIT` de B5.
- **Bloqueos:** R1 C → R2 X (perfil nuevo, por id) → ranura X (rol estudiante) → R3 X (membresía nueva) → HOLD.
- **Resultados:**
  - perfil inexistente y organización activa → `OK` (T);
  - perfil ya existente → `VALIDATION_FAILED` (E);
  - organización no activa → `ORG_UNAVAILABLE` (E).

## E7. Límite por cuenta u organización

- **No se implementa en la 4c.** Ignacio lo dejó para cuando se definan los planes. Si se añade, será una segunda clave
  (`R1²` por organización) que se toma antes que R4², y el orden global lo admite sin cambios.

---

# Adenda de la etapa 4d (2026-12-19): decisiones de implementación de los contratos de §11.2

Los contratos de F1 (X4), C7 (H24), C1/C4 (H25), C3/ARCHIVE/C4 (H26), TURN_END (X5) y la fila corregida de CON-38 (X6) ya estaban
aprobados en la revisión 7. Lo que sigue son los detalles que la revisión 7 no fijaba. Los decidió Claude.

- **F1, orden de evaluación** (los rechazos llegan a HOLD con los mismos bloqueos que el éxito, incluido R8 X de la
  conversación si ya existe, y sin escribir):
  1. relaciones (inexistente o ajena) → `NOT_FOUND`;
  2. membresía:
     - no estudiante, anonimizada, `pending` o `removed` → `NOT_FOUND`;
     - `suspended` → `ACCOUNT_SUSPENDED`;
  3. organización no activa → `ORG_UNAVAILABLE`;
  4. inscripción no `active` → `NOT_FOUND`;
  5. clase archivada o actividad no publicada → `ASSIGNMENT_UNAVAILABLE` (X6);
  6. **clase por encima de su límite** (respuesta 2 de Ignacio) → `ENTITLEMENT_LIMIT`, motivo `class_over_capacity`.
- **El paso 6 no toma R4^2.** Tomarla serializaría todos los mensajes de una clase. Lee el recuento y el límite en una sola
  sentencia (una instantánea confirmada). No protege ninguna invariante, es una regla de negocio: si una compra o cancelación
  de paquete llega a la vez, el resultado es el de uno de los dos órdenes. Hay una excepción declarada a la regla del instante
  efectivo: el paso 6 usa el reloj antes de R8 X, porque después de R8 la ruta de éxito ya escribió la conversación.
- **Con `seat_base` nulo, F1 no bloquea.** El error de configuración ya se informa en las altas, que devuelven `INTERNAL`.
- **C7** añade `ENTITLEMENT_LIMIT` (4c) a su contrato.
- **ARCHIVE** pasa a tener el contrato de C3: `TEACHER_INVALID` / `NOT_FOUND` / `FORBIDDEN` / `INVALID_STATE_TRANSITION` / `OK`.
  - Una clase de otra organización da `NOT_FOUND`, no `FORBIDDEN`, para no revelar que existe.
- **C4:**
  - clase inexistente → `NOT_FOUND`;
  - profesor no activo o de otra organización → `TEACHER_INVALID`;
  - titular actual → `ALREADY_ASSIGNED` (I, sin escrituras);
  - una clase archivada se puede reasignar.
- **V10** (verificador): el titular de una clase es una membresía de profesor de la misma organización. Control negativo en
  INT-19.
- **TURN_END:**
  - `committed` → `ALREADY_COMMITTED`;
  - `expired`, o `reserved` vencido (`expires_at <= t`) → `TURN_EXPIRED`;
  - desaparece `NOT_RESERVED`.
- **Carga pgbench de F1 (C9-7, celda c3):** solo inserta el turno si la clase está activa. Los bloqueos no cambian.
- **Limitación del arnés:** V5 comprueba la relación de un `DEFERRED` al final. En CON-38p/q, orden B, la segunda operación la
  retira después y legítimamente, así que en esas dos celdas se omite solo ese mensaje. El post del escenario comprueba el
  resto.
