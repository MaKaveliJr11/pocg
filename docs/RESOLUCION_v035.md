# Resolución de hallazgos de PoC-G (v0.3.5): O-1, D-1, D-2, D-3 y C9-3

Decisiones recibidas el 2026-12-16. Todo lo que sigue se ejecuta en **PostgreSQL 16.15 local**; nada de esto valida Supabase.
Etiquetas: [APROBADO] = decisión de la persona responsable; [IMPLEMENTADO] = hecho en el repositorio de PoC-G;
[PENDIENTE] = falta una decisión; [RIESGO A VALIDAR] = no comprobado aquí.

## 1. O-1: V3 y turnos vencidos [APROBADO] [IMPLEMENTADO]

### 1.1 Nuevo predicado de V3

```sql
-- V3 (C.7, tras O-1): miembros anonimizados con un turno reserved VIGENTE en el instante de anonimizar
SELECT m.id, h.id
FROM memberships m
JOIN conversations v ON v.student_membership_id = m.id
JOIN help_turns h    ON h.conversation_id = v.id
WHERE m.anonymized_at IS NOT NULL
  AND h.status = 'reserved'
  AND h.expires_at > m.anonymized_at;
```

**Coherencia con P2.** P2 (paso 7 de E8a) cuenta un turno como bloqueante si `h.status = 'reserved' AND h.expires_at > now()`.
E8a escribe `anonymized_at = now()` en la misma transacción, y `now()` es constante dentro de una transacción. Por tanto
«vigente para P2 cuando E8a decidió» es exactamente `h.expires_at > m.anonymized_at`. La frontera es la misma en los dos:
un turno con `expires_at = anonymized_at` no es vigente (desigualdad estricta), y lo comprueba `INT-19-O1-frontera`.

Se eligió `anonymized_at` y no `now()` del momento de la verificación porque con `now()` una violación real, como una
anonimización con un turno vigente, desaparecería del informe en cuanto el turno venciera, a los 10 minutos.

**Sin otros cambios en C.7.** V1, V2, V4, V5 y V6 no cambian. V5 sigue exigiendo V1–V3 vacías tras `ANONYMIZED` y ahora usa el
V3 nuevo.

### 1.2 Estado `reserved` temporal tras el vencimiento

Un turno puede **seguir en `reserved` después de `expires_at`** hasta que el job de caducidad lo marque `expired`. En esa ventana:
- No cuenta para P2. E8a puede anonimizar: es la decisión O-1.
- No cuenta para V3.
- [RIESGO A VALIDAR] También debería dejar de contar para el presupuesto (R12) y para «un turno en curso» de F1, pero eso queda
  fuera de PoC-G porque el F1 simplificado no tiene presupuesto. Debe comprobarse en PoC-F.
- [PENDIENTE] Si TURN_END (cerrar o consumir el turno) debe **rechazar** un turno vencido que sigue en `reserved`. La operación auxiliar
  de PoC-G no comprueba el vencimiento, así que lo cierra (`committed`) si llega antes que el job, como en la prueba J-3b.
  No lo he cambiado porque es una regla del orquestador, no de E8a.

### 1.3 Contrato del job de caducidad (`J-expire`)

Implementación de prueba: `pocg/ops.py::j_expire_batch` y `j_expire_all`. Índice parcial de apoyo:
`help_turns (expires_at) WHERE status = 'reserved'`.

```sql
-- un lote, en su propia transacción READ COMMITTED
WITH c AS (
  SELECT id FROM help_turns
  WHERE status = 'reserved' AND expires_at <= now()
  ORDER BY id LIMIT $1
  FOR NO KEY UPDATE SKIP LOCKED)
UPDATE help_turns h SET status = 'expired'
FROM c
WHERE h.id = c.id AND h.status = 'reserved' AND h.expires_at <= now()
RETURNING h.id;
```

| Propiedad | Comportamiento esperado | Prueba |
|---|---|---|
| Predicado | Solo `reserved` con `expires_at <= now()`. Es el complemento exacto de la vigencia de P2 y V3. | J-1 (vigentes y `committed` intactos) |
| Idempotencia | Repetir el job no cambia nada más: la segunda ejecución transiciona 0. `expired` es terminal. | J-1 |
| Instancias concurrentes | Dos ejecuciones simultáneas transicionan conjuntos disjuntos (`SKIP LOCKED`), cada turno una sola vez y sin esperar. | J-2 |
| Frente a TURN_END | Gana exactamente una transición. Si el job retiene la fila, TURN_END espera, ve el turno ya no `reserved` y devuelve `NOT_RESERVED`. Si TURN_END retiene, el job salta la fila sin esperar y el turno queda `committed`. | J-3a, J-3b |
| Bloqueos | No toma R1–R8 ni bloqueos de aviso: la transición vencido → `expired` no cambia ninguna relación P1/P2, porque P2 y V3 ya ignoraban el turno. Solo bloquea filas de `help_turns`, y con `SKIP LOCKED`: nunca espera, así que no puede formar parte de un interbloqueo. | J-2, J-3b y mezcla (40P01 = 0) |
| Fallo a mitad | Lote en su propia transacción: si se interrumpe, se deshace entero y la siguiente ejecución lo retoma. | Por construcción |
| No sobrescribe cierres | `committed` y `released` (aunque estén vencidos) no se tocan, y en carrera con TURN_END hay una sola transición. | J-1, J-4 (× 1.000), guardia |
| P2 no depende del job | E8a decide igual antes y después de que el job marque `expired`. | J-5 |
| Pendientes de `SKIP LOCKED` | Se recuperan en la pasada siguiente, una vez termina quien retenía la fila; al final de cada mezcla, 0 pendientes tras la pasada final. | J-6, mezcla (`j_backlog_*`) |
| Frecuencia | [PENDIENTE] Producto u operación. En la mezcla de PoC-G se ejecuta cada 5 s en su propio hilo y conexión. | `mix.jsonl` (`J_EXPIRE`) |

## 2. D-1: CON-37c [APROBADO]

Con una inscripción **pending en una clase activa**, E8a devuelve `DEFERRED(pending_enrollment)` y C8 conserva `OK`.
Ya estaba implementado así: `pocg/scenarios.py`, tabla `expect` de CON-37c y comprobación posterior `p37c`. Cambia solo su estado
documental, que pasa de «desviación pendiente» a «aprobada», en la matriz de trazabilidad y en el veredicto. El código no cambia,
así que la evidencia anterior de CON-37c sigue siendo válida. Aun así, las 4.400 deterministas se repiten en v0.3.5 con el V3
nuevo (véase §5).

## 3. D-3: CON-38 [APROBADO]

En CON-38 la clase K1 se archiva en el **fixture**. Es una **adaptación del dato de C.4 para aislar P2**: con K1 activa y S1 inscrito,
P1 haría que E8a se aplazara por `active_enrollment` en los dos órdenes y P2 (el turno reservado) nunca se ejercitaría.
**No cambia ninguna regla de negocio de E8a**: P1 sigue contando inscripciones `active`/`pending` en clases `active`, y P2 turnos
`reserved` vigentes. El F1 simplificado exige inscripción `active`, no clase activa, para poder reservar el turno en la clase
archivada. Ya estaba implementado así: `pocg/scenarios.py::s38`.

## 4. D-2, D-4 y D-5: sin decisión explícita [PENDIENTE]

Las instrucciones nombran «D-1 a D-3», pero solo dan decisión para D-1 y D-3. No doy D-2 por aprobada:
- **D-2** (`invitations.membership_id`) sigue como desviación de modelado declarada.
- **D-4** (activación pendiente como membresía `suspended` + perfil `pending`) sigue como desviación de modelado declarada.
- **D-5** (índices de FK) sigue como desviación de modelado declarada. El nuevo índice parcial de J-expire se añade bajo O-1.

## 5. Qué pruebas se repiten y cuáles se conservan

| Prueba | Mecanismo `rows` (v0.3.4) | Motivo |
|---|---|---|
| Confirmaciones C.1 + J-1..J-3 | Se repiten | Hay pruebas nuevas (J-expire). |
| Interbloqueo deliberado y mutaciones | Se repiten | Validez del arnés con el código nuevo. |
| Deterministas (4.400 + CON-38v) | Se repiten | V3 forma parte de la comprobación de cada iteración. Son baratas (unos 45 s). |
| INT-19 | Se repite | Cambian sus condiciones: V3 nuevo, conjuntos válidos con turnos vencidos y prueba de frontera. |
| Mezcla 2 × 30 min | Se repite | Hay que verificar V3, y ahora J-expire corre durante la mezcla. |
| Inanición (C9-7) | Se repite | Hay instrumentación nueva (muestreo de esperas, sonda de latencia de F1) para comparar con las alternativas. |
| Carrera libre (110.000) | **Se conserva** (`results/full_pass1` y `results/full_pass2`) | Véase abajo. |

**Por qué no hace falta repetir la carrera libre con `rows`.**
1. **El predicado de V3 solo se estrecha.** El nuevo V3 es el antiguo con una condición más (`AND h.expires_at > m.anonymized_at`), así que
   V3(nuevo) ⊆ V3(antiguo). La carrera dio V3(antiguo) = 0 en las 220.000 iteraciones, luego V3(nuevo) = 0.
2. **El código de las operaciones no cambió.** El mecanismo `rows` ejecuta las mismas sentencias. El cambio de `TURN_END` (devolver
   `NOT_RESERVED` si no transiciona) no afecta a la carrera, que no usa `TURN_END`.
3. **La carrera nunca produce turnos vencidos.** Los turnos duran 10 minutos y cada iteración dura milisegundos.

4. **El único cambio posterior del código de la carrera no la afecta.** `det.run_race_iteration` deduce ahora el orden por las marcas de
   commit solo cuando los dos órdenes dan el mismo par de resultados (escenarios de colisión de `advisory`). Ninguno de los 11
   escenarios de C.6 está en ese caso, así que su ruta no cambia.

La procedencia queda en `VERDICT.md` (tabla «Procedencia de las etapas») y en `summaries.json` (`reused_from`), y los registros
originales se copian como `reused_race.jsonl`.

**Con otro mecanismo (`gate`, `advisory`) no se conserva nada**: cambia la ruta de bloqueo de todas las operaciones. Un mecanismo que
supere C9-7 ejecuta la batería completa, con las 110.000 carreras por pasada. Un mecanismo que no lo supere no la ejecuta: el
rechazo ya es definitivo y queda documentado.

## 6. C9-3: por qué sigue inconcluso y qué falta

**Criterio original:** 0 interbloqueos (40P01) en **todas** las ejecuciones normales, es decir deterministas, carrera libre, mezcla
e inanición, del perfil completo y en las dos pasadas.

**Lo que había, con `rows` y v0.3.4:**

| Ejecución normal | Pasada 1 | Pasada 2 | 40P01 / «deadlock detected» |
|---|---|---|---|
| Deterministas | 4.400 / 4.400 | 4.400 / 4.400 | 0 / 0 |
| Carrera libre | 110.000 / 110.000 | 110.000 / 110.000 | 0 / 0 |
| Mezcla | 2 × 30 min | 2 × 30 min | 0 / 0 |
| Inanición | **1.005 / 6.000 intentos** | **1.005 / 6.000 intentos** | 0 / 0 en lo ejecutado |

En cada pasada, cinco celdas de inanición (E8a con W = 8, 32 y 128; C3 con W = 32 y 128) se detuvieron al primer intento:
ese intento quedó sin completar a los 65 s y el arnés terminó su sesión. **Faltan 9.990 intentos de inanición** (4.995 por pasada).
Además, los 10 intentos terminados por el arnés no son ejecuciones normales completas. Solo C3 con W = 8 (2 × 1.000) se completó.

**Error del veredicto anterior (corregido).** El `VERDICT.md` de cada pasada de v0.3.4 mostraba C9-3 como «APROBADO (local)»,
porque `pocg/verdict.py` solo comprobaba que la etapa de inanición *existiera*, no que sus celdas se hubieran completado. Era una
sobreafirmación. Ahora C9-3 es **INCONCLUSO** cuando falta cualquier ejecución normal, y la lista de lo que falta aparece en el
detalle del criterio.

**Consecuencia.** Con `rows`, C9-3 **no puede cerrarse**: esas ejecuciones no pueden completarse porque cada intento se queda sin
terminar por inanición, que es justo el rechazo de C9-7. Para un mecanismo alternativo, C9-3 se cierra si las ejecuciones normales
completas de ese mecanismo (4.400 + 110.000 + 2 × 30 min + 6.000 por pasada, en las dos pasadas) dan 0 interbloqueos.
