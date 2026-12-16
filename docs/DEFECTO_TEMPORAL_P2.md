# Consistencia temporal de P2 y E8a (punto 4 del pedido de 2026-12-16 08:52)

**Estado: DEFECTO DETECTADO (T-1). Este punto NO se declara aprobado.** El parche se propone aparte
(`patches/0001-instante-efectivo-P2-C6-F1.patch`) y **no** se ha aplicado a la batería del commit `dfd6c3e`.

## 1. Semántica temporal actual (commit dfd6c3e)

| Punto | Expresión | Instante real |
|---|---|---|
| P2 en E8a (paso 7) | `h.status='reserved' AND h.expires_at > now()` | `now()` = `transaction_timestamp()` = **inicio de la transacción de E8a** (su `BEGIN`), **antes** de cualquier espera por los bloqueos R3–R7. |
| Escritura de E8a | `anonymized_at = now()` y `removed_at = now()` | El mismo instante de inicio. |
| V3 (tras O-1) | `h.expires_at > m.anonymized_at` | Ese mismo instante de inicio. **V3 evalúa exactamente la regla que aplicó E8a**: son coherentes entre sí. |
| J-expire | `expires_at <= now()` en su propia transacción corta, que nunca espera (`SKIP LOCKED`) | Prácticamente el reloj actual. |
| F1 | `expires_at = now() + 10 min` | Inicio de la transacción de F1, antes de sus esperas (véase T-3). |

## 2. Hallazgos

**T-1 (E8a / P2): la referencia temporal es anterior al momento efectivo de la comprobación.**
- Si E8a espera un bloqueo durante Δ segundos, P2 considera vigente un turno que venció durante esa espera.
- **Dirección del error: conservadora.** Como `now_tx ≤ t_efectivo`, todo turno vigente en el momento efectivo también lo es en `now_tx`.
  El defecto **solo** puede producir un aplazamiento de más (`DEFERRED(in_flight_turn)` cuando ya no había turno en curso). **Nunca** puede
  anonimizar con un turno vigente, así que no puede violar V3 ni ninguna invariante.
- Incumple el requisito de que el instante sea coherente con la comprobación posterior a las esperas.
- Cuánto se aplaza de más depende de cuánto espere E8a. Con `rows` y carga de chat, la espera era ilimitada (C9-7). Con `advisory`, la
  batería midió un máximo de 0,34 s.
- Reproducción: verificación posterior D3-a (`tools/xaudit_dynamic.py`). Un turno que vence 1,5 s después de que E8a empiece a esperar un
  R3 retenido. Resultado esperado con el código actual: `DEFERRED(in_flight_turn)` con el turno ya vencido en el momento de la comprobación.

**T-2 (C6): mismo defecto en la caducidad del código de acceso, en la dirección peligrosa.**
- `expires_at > now()` con `now()` del inicio de la transacción. Un código que caduca mientras C6 espera R3 X se **acepta**.
- No afecta a P1/P2 ni a las invariantes V1–V6, pero es un fallo de corrección de C6 (una operación del inventario).
- Reproducción: D3-d.

**T-3 (F1): el vencimiento del turno se mide desde el inicio de la transacción.**
- `expires_at = now() + 10 min`: si F1 espera Δ, el turno nace con 10 min − Δ de vigencia.
- Unido al [PENDIENTE] de `RESOLUCION_v035.md` §1.2 (TURN_END no comprueba el vencimiento), un turno largo podría seguir en curso cuando
  ya no cuenta para P2. Es un [RIESGO A VALIDAR] en PoC-F y el orquestador, no un fallo de las invariantes de PoC-G.
- Los scripts de pgbench usan la misma expresión.

**Comprobaciones que sí se cumplen:**
- V3 aplica la misma regla temporal que E8a, porque compara con el `anonymized_at` que E8a escribió.
- J-expire no es necesario para que E8a decida bien. Lo demuestra J-5 de la batería formal: decide igual con el turno vencido sin marcar
  que con el job ya ejecutado, y se aplaza con un turno vigente.

## 3. Parche propuesto (no aplicado)

`patches/0001-instante-efectivo-P2-C6-F1.patch`, sobre `pocg/ops.py`:
- **E8a (estudiante y profesor):** `t_check := clock_timestamp()` se toma **una sola vez, después de todos los bloqueos** (tras el punto de
  retención, al inicio del paso 7). P2 usa `h.expires_at > t_check`, y `anonymized_at` y `removed_at` se escriben con `t_check`. V3 no cambia
  y sigue evaluando la regla aplicada. Con los bloqueos tomados, ningún turno puede pasar a vigente entre `t_check` y el COMMIT: crear uno
  exige R3 C, incompatible con el R3 X de E8a, y ninguna operación prolonga un `expires_at`.
- **C6:** `expires_at > clock_timestamp()` en la lectura posterior a los bloqueos.
- **F1:** `expires_at = clock_timestamp() + 10 min`. Los scripts de pgbench necesitarían el mismo cambio.
- La versión de demostración `E8aCheckInstant` de `tools/xaudit_dynamic.py` aplica la misma regla de E8a **solo dentro de la herramienta**,
  para comprobar el comportamiento esperado: D3-b (turno vencido durante la espera → `ANONYMIZED`, V3 = 0) y D3-c (turno vigente →
  `DEFERRED(in_flight_turn)`).

## 4. Batería de regresión necesaria si se aplica el parche

Si se aplica, se hace en un commit nuevo, sin mezclar su evidencia con la de `dfd6c3e`:
1. **Pruebas nuevas y formales:**
   - T-P2-1: turno que vence durante la espera de E8a → `ANONYMIZED`; con el código antiguo, `DEFERRED`.
   - T-P2-2: turno vigente → `DEFERRED(in_flight_turn)`.
   - T-P2-3: frontera `expires_at = t_check` → no vigente.
   - T-C6-1: código que caduca durante la espera → `CODE_INVALID`.
   - Cada una con 200 repeticiones y observación del bloqueo.
2. **E8a cambia en todas sus rutas.** Batería completa del mecanismo elegido en las dos pasadas: deterministas 4.400, carrera 110.000,
   INT-19 (frontera O-1 con `anonymized_at = t_check`), mezcla 2 × 30 min, mutaciones, interbloqueo deliberado, cobertura V-ADV-1..3
   (la secuencia de bloqueos no cambia, pero hay una sentencia nueva) y C9-7. La inanición se repite porque E8a añade una sentencia.
3. **Comportamientos J-1..J-6** sin cambios esperados.
