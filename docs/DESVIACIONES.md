# Desviaciones y observaciones respecto al plan C.1-C.11

Cada punto es una decision tomada al implementar porque el texto de C.3-C.6 no se puede ejecutar literalmente
sin contradecirse. Ninguna esta oculta: los resultados esperados viven en `pocg/scenarios.py` (tabla `expect`) y
se pueden cambiar en una linea si se decide otra cosa.

**Estado tras las decisiones del 2026-12-16 (v0.3.5):** O-1, D-1 y D-3 **aprobadas**; D-2, D-4 y D-5 siguen como desviaciones de
modelado declaradas, sin decision explicita. Detalle en `docs/RESOLUCION_v035.md`.

| Id | Donde | Problema | Decision tomada | Impacto |
|---|---|---|---|---|
| D-1 **[APROBADA]** | CON-37c (C8), orden B | C6.4 dice que S1 tiene una inscripcion *pending* en K1 (activa). Con P1 = "inscripciones active o pending en clases active", E8a veria P1 > 0 en orden B y NO podria devolver ANONYMIZED como indica la tabla. | Orden B esperado: E8a = `DEFERRED(pending_enrollment)` y C8 = `OK` (S1 sigue activo). Orden A: `DEFERRED(active_enrollment)` / `OK`. | La invariante V1 se sigue comprobando; cambia solo el resultado esperado de ese escenario. Alternativa: poner la inscripcion pending en una clase no vigente (entonces el orden A no aplazaria). |
| D-2 [declarada, sin decision] | C.3, `invitations` | La tabla no tiene columna que vincule la invitacion con una membresia, pero E8a toma `L(R6, X, invitaciones de M)` y B3/B7 la aceptan por S1. | Se anade `invitations.membership_id` (nulo). | Solo infraestructura de prueba. |
| D-3 **[APROBADA: adaptacion del fixture para aislar P2; no cambia reglas de E8a]** | CON-38 | F1 exige una inscripcion `active` (R7) y una clase; con K1 *active* y S1 inscrito, P1 > 0 y E8a aplazaria por `active_enrollment` en ambos ordenes, sin ejercitar P2 (turno reservado). | En CON-38, K1 esta *archived*; F1 simplificada exige inscripcion `active` pero no clase activa. Entonces P1 = 0 y se prueba P2. En orden B E8a marca la inscripcion residual `removed` (K-7) y F1 devuelve NOT_FOUND. | Es un ajuste de dato de C.4 para CON-38. Si en produccion F1 exige clase activa, P2 solo es alcanzable cuando el turno ya estaba reservado antes de que la clase se archive; se cubre con la variante CON-38v. |
| D-4 [**sustituida en v0.3.8 por X1**: perfil `provisioned` + membresía `pending`; ver docs/DISENO_v038.md §1] | CON-37e (B7) | C.3 no tiene estado "activacion pendiente" para membresias. | `memberships.status = 'suspended'` y `profiles.account_status = 'pending'` modelan la activacion pendiente; B7 los pasa a `active`. | Solo modelado de prueba. |
| D-5 [declarada, sin decision] | C.3 | C.3 no menciona indices. | Indices sobre columnas de FK. | No cambian los bloqueos de fila. |
| O-1 **[RESUELTA: V3 ignora los reserved vencidos al anonimizar; contrato de J-expire]** | C.5 paso 7 vs V3 | P2 usa turnos `reserved` **no vencidos**, V3 usa `status='reserved'` sin mirar caducidad. Un turno reservado y vencido (aun no marcado `expired`) permitiria anonimizar y dispararia V3. | Se implementa literalmente C.5 y C.7; ningun escenario crea turnos vencidos. **Es un hueco de especificacion**, no un resultado de prueba: hay que decidir si V3 debe ignorar los vencidos o si E8a debe tratarlos como vigentes hasta que J-job los marque `expired`. | Resuelto en v0.3.5 (`docs/RESOLUCION_v035.md` §1). |
| O-2 | C.5 E8a, paso 8 | "DEFERRED sin cambios": no se guarda `anonymize_deferred_reason`. | No se escribe. | La columna existe pero queda sin uso en la prueba. |
| O-3 | C.7 | V1-V4 y V6 se ejecutan acotadas a la organizacion de cada iteracion (las tablas contienen filas de otras iteraciones); al final de cada etapa y en la mezcla se ejecutan globales, tal como estan en C.7. | Parametro `org` en `verify.run_v`. | Equivalente para iteraciones que no comparten filas. |
| O-4 | C.8 inanicion | La carga continua se genera con `pgbench` (procesos en C) y no con hilos Python, para que el GIL no sea el cuello de botella. La clase/estudiante bajo carga y el F1 simplificado son los de C.5. | `pocg/starvation.py`. | Ver docs/RIESGOS.md. |
| O-5 | Parada anticipada de inanicion | Un intento de E8a bajo inanicion puede tardar 60 s (lock_timeout). | Si el rechazo ya es inevitable (mas intentos > T_max que los que admite 99,9 % de los planificados, o 3 intentos >= 60 s) se detiene la celda y se **registra** `early_stop` con intentos ejecutados y planificados. No se reduce ningun perfil en silencio. | Perfil `full`: la celda queda RECHAZADA; no se ejecutan los intentos restantes de esa celda. |

## Evidencia de las ejecuciones `full` (instancia local, no Supabase)

- O-1 confirmado con datos: en las 4 ejecuciones de mezcla (2 pasadas x 2) V3 > 0 solo con turnos ya vencidos al anonimizar (303, 252, 235, 315) y 0 con turnos vigentes. V1, V2, V4 y V6 = 0. Desglose en `v3_split_final` de `mix.jsonl`.
- `results/_superseded/` conserva ejecuciones descartadas: la primera pasada 1 (dos fallos del arnes: lectura inconsistente de pg_stat_activity y backends de pgbench sin drenar) y la mezcla de la pasada 1 sin desglose de V3. No cuentan para el veredicto.
- Inanicion (C9-7): E8a rechazado con W=8/32/128 y C3 rechazado con W=32/128 en ambas pasadas; C3 con W=8 aprobado.

## Nuevas en v0.3.5

| Id | Donde | Decision | Impacto |
|---|---|---|---|
| O-6 | `TURN_END` (auxiliar) | Devuelve `NOT_RESERVED` si el turno ya no estaba `reserved` (antes devolvia `OK` siempre). | Permite comprobar que J-expire y el cierre del turno no transicionan los dos. No es una operacion del plan. |
| O-7 | Mecanismos alternativos | `--lock-mech gate|advisory` (v0.3.1 §3.1). `gate`: CON-38v `pre` no aplica (TURN_END toma R0 compartido y debe esperar a E8a). `advisory`: funciones de prueba `pocg_akey` y `pocg_alock` en `sql/schema.sql`. | Ver `docs/MECANISMOS.md`. No son funciones de produccion. |
| O-8 | Veredicto C9-3 | Corregido: ahora exige que TODAS las ejecuciones normales esten completas (antes bastaba con que existiera la etapa de inanicion). | Los `VERDICT.md` de v0.3.4 mostraban C9-3 «APROBADO (local)» por error. |

## v0.3.7 (docs/DECISIONES_v037.md)

| Id | Elemento | Desviacion o cambio | Motivo |
|---|---|---|---|
| O-6b | `TURN_END` | Devuelve `TURN_EXPIRED` sin confirmar si el turno ya vencio (instante tras R9) y `NOT_FOUND` si el turno no es de la conversacion. | Regla de F5 del maestro v0.3 ("reserved y vigente; si no, TURN_EXPIRED"). Corrige `RESOLUCION_v035.md` §1.2, que la marco PENDIENTE por error. |
| O-8 | Reinscripcion (C6, C7, B3, B7, M1) | Estados de la inscripcion distinguidos (inexistente / active / pending / removed) con resultados explicitos; R7 X de la fila existente. | Hallazgos H1-H6; decisiones D1-D4. |
| O-9 | Relaciones entre entidades | C6, C7, B3, B7, C8, UNENROLL, F1 y M1 validan la correspondencia de ids y organizacion; `NOT_FOUND` / `CODE_INVALID` / `INVITATION_INVALID` segun la operacion. | Hallazgos H7-H11, H15-H18. |
| O-10 | M1 | Toma R2 C del perfil (no estaba en C.5 ni en la aprobacion explicita); valida rol, estado y perfil (D5). | El estado del perfil decide active/suspended; B7 lo cambia con R2 X. |
| O-11 | UNENROLL | `NOT_FOUND` / `INVALID_STATE_TRANSITION` en vez de `OK` sin transicion. | D7, contrato de C8 en el maestro v0.3. |

## Cierre de v0.3.7 (docs/CIERRE_v037.md): desviaciones encontradas, SIN corregir todavia

| Id | Elemento | Desviacion | Estado |
|---|---|---|---|
| O-10 | M1 | R2 C aprobado (D1 del cierre). Prueba V-P (`pscen`, commit `a1a2e05`). | Cerrada |
| O-12 | Membresias (desde v0.3.6, K-2) | Una membresia viva por (organizacion, usuario): ranura R3 sub 0, indice parcial y V7. v0.2 §3.4 permite una por rol (`(organization_id, user_id, role)`). `ROLE_MISMATCH` de M1 depende de esta restriccion. **No estaba documentada.** | Pendiente: decision R-1 |
| O-13 | C7 (H24) | Clase inexistente -> `CLASS_INVALID`; clase de otra organizacion -> `NOT_FOUND` o `CLASS_INVALID` segun su estado: revela existencia y estado (maestro §6.1, §9). | Pendiente: siguiente conjunto de cambios |
| O-14 | C1, C4 (H25) | No comprueban que el profesor sea de la organizacion de la clase (en produccion lo impone la clave compuesta, que el esquema de la PoC no tiene). Ninguna invariante lo vigila. | Pendiente: V10 + comprobacion |
| O-15 | C4, ARCHIVE (H26) | Devuelven `OK` sin transicion. | Pendiente |
| O-16 | C8 | Devuelve `ENROLLMENT_INVALID` donde el maestro (C8) usa `INVALID_STATE_TRANSITION`. | Pendiente: R-2 |
| O-17 | B7 | Devuelve `INVITATION_INVALID`; el maestro B7 usa `CODE_INVALID` / `CLAIM_EXPIRED` (la PoC no modela `claim_nonce`). | Documentada; se traduce en la funcion real |
| O-18 | Mezcla | No comprueba V5 sobre el resultado de cada E8a (C9-1 no lo exige en la mezcla). | Limitacion; prueba propuesta |
