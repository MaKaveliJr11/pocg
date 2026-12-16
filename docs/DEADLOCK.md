# Prueba obligatoria de interbloqueo deliberado

Implementacion: `pocg/deadlock.py`. Valida que el arnes **detecta** un 40P01 real; si no lo detecta, el arnes se declara invalido.

Datos: dos filas de `memberships` (A = S1, B = S2) de una organizacion nueva por repeticion. Todas las sentencias de bloqueo son
`SELECT id FROM memberships WHERE id = <fila> FOR NO KEY UPDATE`  (= `L(R3, X, fila)`), en transacciones `BEGIN ISOLATION LEVEL READ COMMITTED` con `lock_timeout = 30 s`.

## Caso INVERTIDO (debe dar 40P01)

| Paso | Sesion | Sentencia | Bloqueo | Resultado esperado |
|---|---|---|---|---|
| 1 | T1 | BEGIN; L(R3,X,A) | fila A en modo NO KEY UPDATE | concedido |
| 2 | T2 | BEGIN; L(R3,X,B) | fila B | concedido |
| 3 | T1 | L(R3,X,B) (asincrono) | espera a T2 | el arnes observa `wait_event_type='Lock'` y `pg_blocking_pids(T1) = {T2}` |
| 4 | T2 | L(R3,X,A) (asincrono) | espera a T1: ciclo T1 -> T2 -> T1 | el arnes observa ambas esperando una a otra |
| 5 | servidor | tras `deadlock_timeout` (1 s) | | exactamente una sesion recibe SQLSTATE `40P01`; hace ROLLBACK |
| 6 | la otra | obtiene el bloqueo pendiente, COMMIT | | continua; ambas sesiones quedan utilizables (BEGIN; SELECT 1; COMMIT) |

Criterios del arnes: exactamente un 40P01; ciclo observado antes de la resolucion; la superviviente confirma; ambas sesiones reutilizables; y el log del servidor contiene una linea `deadlock detected` por repeticion.

## Caso CONTROL (orden consistente A -> B en ambas; no debe dar 40P01)

T1: L(A); T2: L(A) (espera, observado); T1: L(B), COMMIT; T2 obtiene A, luego L(B), COMMIT. Cualquier error es fallo (detecta falsos positivos del arnes).

## Relacion con la mutacion M3

"Orden de bloqueo invertido debe producir 40P01 en el escenario deliberado" = caso INVERTIDO. Las mutaciones M1 (E8a sin R3) y M2 (E8a sin R4) estan en `pocg/stages.py::stage_mutations`.
