# Cambios de `DISENO_v038.md`: revisión 3 → revisión 4

**Sin código y sin cambios en el repositorio.** Los dos documentos se entregan fuera del repositorio hasta que los revises. Las
secciones «§» son de la revisión 4.

## 1. Correcciones, justificación y secciones afectadas

| # | Punto | Corrección | Justificación | Secciones |
|---|---|---|---|---|
| C4-1 | **C8 y V13** (bloqueante) | C8 toma **R2 C** del perfil de S (descubierto por `user_id`, inmutable). Con S `pending` y el perfil `provisioned` → **`INVALID_STATE_TRANSITION`** (C8-3). Con S `active`, el perfil no se consulta | La revisión 3 permitía activar una membresía `pending` sin definir el perfil: podía dejar `provisioned` + `active`. C8-3 es un estado **válido** (cumple V13/V14), aunque las operaciones modeladas no lo alcanzan; por eso es un rechazo de negocio y no `INTERNAL` | §10, §12, §13, §22 |
| C4-2 | Guardia para V13 | `memberships` `pending` → `active` exige R2 (C o X) del perfil. B7 (R2 X) y C8 (R2 C) lo cumplen | Impide que cualquier otra ruta active una membresía sin leer el perfil bajo bloqueo | §12 |
| C4-3 | Serialización de C8 frente a B7 | **R-C8-B7:** el mismo usuario, B7 activa el perfil por otra membresía mientras C8 lo lee. **MUT-C8-R2** y omisión COV | Prueba que el R2 C de C8 hace falta y es suficiente | §10, §22 |
| C4-4 | **Validez de la invitación en B7** | Orden de evaluación explícito. Motivos internos separados (`missing`, `consumed`, `revoked`, `expired`, `mismatch`, `not_pending_activation`) bajo un error público uniforme | Maestro B3: respuesta única. Tú pediste probar cada causa por separado | §5, §6 |
| C4-5 | **Estados reales frente a no modelados** | Tabla §5: en el esquema actual solo existen `pending` y `accepted`. `revoked` y `expires_at` **son del maestro** (v0.2 §3.5, B2), pero no de la PoC → **[DA-2]**. `claiming` y `expired` (barrido) no se modelan y se declaran | «No inventes estados»: solo se proponen estados que define el maestro | §5, §18 |
| C4-6 | **B7 y la organización** | **[DA-3]** B7 toma R1 C (organización de S, inmutable) y devuelve `ORG_UNAVAILABLE` si no está activa. **T-ORG-B7** y **MUT-ORG-B7** | La excepción de la clase archivada (D5-d) no debe extenderse; sin esta regla, B7 activaría cuentas en organizaciones suspendidas | §6, §12, §22 |
| C4-7 | La excepción D5-d, delimitada | Solo cubre el paso 6 (clase archivada). B7-12 y B7-13 prueban que **no** cubre la organización ni el vencimiento | Pedido expresamente | §6 |
| C4-8 | **Matriz B7 exhaustiva** | De 15 a 22 filas: inexistente (B7-6), de otra organización (B7-7), vencida (B7-8), revocada (B7-9), consumida (B7-10), organización inactiva (B7-11), sus combinaciones (B7-12, B7-13) | Pedido expresamente | §6.1 |
| C4-9 | **`max_uses = NULL`** | **[DA-4]** NULL = **ilimitado** (v0.2 «nulo», C5 «opcional»). Comparación **explícita** en la operación; V12 con `max_uses IS NOT NULL`. `CHECK (max_uses > 0)` | La revisión 3 comparaba sin definir NULL: el resultado dependía de la semántica de NULL en SQL | §7, §8 |
| C4-10 | Matriz C6 con NULL | Por defecto `max_uses = NULL`. Filas nuevas: **C6-32** (NULL con `use_count` alto → `OK`), **C6-33** (último uso), **C6-34** (agotado). Recuentos y referencias actualizados | Que cada semántica de `max_uses` tenga su fila | §7.2, §8 |
| C4-11 | Pruebas de usos | T-USE-1 y T-USE-2 con `max_uses = N`; **T-USE-3** (NULL, sin límite); **MUT-USE-NULL**. Datos de prueba: NULL por defecto. Mezcla: 70 % NULL / 30 % con límite 1–5 | Pedido expresamente | §8, §22 |
| C4-12 | **Revocación de códigos** | **[DA-5]** Auxiliar REVOKE_CODE (R6 X) y **T-REV-C6** | C6-3 solo se probaba con datos fijos; ahora la revocación tiene prueba de serialización | §7.3, §11.2, §22 |
| C4-13 | **V14, revisión transversal**: error real de la revisión 3 | M1 permitía `suspended` → `pending`. Una suspensión administrativa conserva las inscripciones `active`, así que se podía violar V14. **[DA-6]** → `INVALID_STATE_TRANSITION`. Desaparece la fila de capacidad `suspended` → `pending` | Encontrado al revisar todas las operaciones | §9, §11.1, §13 |
| C4-14 | **V13/V14 en todas las operaciones** | Tabla operación por operación (B5, M1, B7, C8, C6, B3, C7, UNENROLL, E8a, resto) con el argumento y la evidencia. Principio de serialización: R3 para las escrituras de membresía e inscripción, R2 para el perfil, impuesto por la guardia | «No basta con detectar corrupción» | §13 |
| C4-15 | Evidencia negativa | **MUT-V14-C8** (C8 sin activar S), **MUT-V14-K7** (E8a sin K-7), **MUT-V13-B7** (B7 sin activar el perfil); **R-C7-C8**; `N-M1-susp-pending`, `N-M1-pending-klass` | Demostrar que las invariantes detectan defectos reales de las operaciones, no solo datos corruptos | §13, §22 |
| C4-16 | B3 con invitaciones vencidas o revocadas | Si se aprueba DA-2, B3 las rechaza (`INVITATION_INVALID`): lo exige el maestro B3 («no caducada»). **T-REV-B3**; **T-INV-1** (frontera temporal) | Coherencia con B7 y con el maestro | §11.2, §22 |
| C4-17 | Revisión integral | Decisiones anteriores (§17.1) y revisión cruzada (§17.2). Desviaciones nuevas O-24 a O-26. B7 toma R1 C: V-P sigue igual (P-B7-C6 está en otra organización) | Pedido expresamente | §15, §17, §18 |

**Decisiones reabiertas:** ninguna, salvo la fila de M1 `suspended` → `pending` (C4-13), que era una contradicción real con V14.

## 2. Decisiones que requieren aprobación explícita

| Id | Propuesta | Alternativa |
|---|---|---|
| DA-1 | C8: R2 C; S `pending` + perfil `provisioned` → `INVALID_STATE_TRANSITION`; guardia `pending` → `active` con R2 | `NOT_FOUND` |
| DA-2 | Invitaciones con `expires_at NOT NULL` y `revoked` (maestro); REVOKE_INV auxiliar; vencimiento por fecha, sin estado `expired` | No modelarlas (limitación sin pruebas) |
| DA-3 | B7 exige la organización activa (`ORG_UNAVAILABLE`, R1 C) | No comprobarla (el maestro B7 no lo exige) |
| DA-4 | `max_uses NULL` = ilimitado; `CHECK (max_uses > 0)` | NULL = `INTERNAL` |
| DA-5 | REVOKE_CODE auxiliar (C5 revocar) | Revocación solo por datos fijos |
| DA-6 | M1 `suspended` → `pending` → `INVALID_STATE_TRANSITION` | Permitirlo sin inscripciones activas |
| DA-7 | (De la revisión 3) `INTERNAL` por integridad en C6/B7; C6 rechaza `suspended`; M1 `klass` sobre `pending` → `INVALID_STATE_TRANSITION` | — |

## 3. Contradicciones abiertas

**Ninguna interna.**

**Diferencias declaradas con el maestro** (dependen de DA-2 y DA-3):

- B7 con `ORG_UNAVAILABLE` (O-25);
- invitaciones sin el estado `expired` (O-24);
- B7 sin `claiming` (O-17).
