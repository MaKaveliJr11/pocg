# Reapertura del mecanismo de bloqueos compartidos (C9-7): compuerta por organización frente a bloqueos de aviso

Alcance: reabrir **solo** el mecanismo de bloqueos compartidos (C.9) con las dos alternativas recogidas en v0.3.1 §3.1. No se rediseña
nada más: orden R1–R12, reglas P1/P2/P3 de E8a, resultados esperados de C.6 y criterios de C.9 son los mismos.
Todo es SQL de **prueba** en PostgreSQL 16.15 local (`pocg/ops.py`, `sql/schema.sql`). No se ha tocado ninguna función de producción.
Los números están en `INFORME_v035.md` y `results/v035/VERDICT.md`.

## 0. Por qué falla el mecanismo actual (`rows`)

C = `SELECT … FOR SHARE` y X = `SELECT … FOR NO KEY UPDATE` sobre la fila. En PostgreSQL, un bloqueo de fila compatible con los ya
concedidos **no hace cola**: un `FOR SHARE` nuevo se suma a los existentes (multixact) aunque haya un `FOR NO KEY UPDATE` esperando.
El que espera lo hace sobre el xid de uno de los poseedores y, cuando ese termina, vuelve a encontrar la fila con otros poseedores
compartidos. Con carga continua de chat (F1, F7), E8a y C3 no entran nunca. Además, `lock_timeout` no lo acota, porque cada espera es
sobre un xid nuevo y el temporizador se reinicia. Es lo que midió v0.3.4: E8a no completa con W = 8, 32 ni 128, y C3 no completa con
W = 32 ni 128.

## 1. Alternativas implementadas

| | Compuerta por organización (`--lock-mech gate`) | Bloqueos de aviso (`--lock-mech advisory`) |
|---|---|---|
| Definición (v0.3.1 §3.1) | «Compuerta única por organización: compartida para chat, exclusiva para todo cambio de estado» | «Bloqueos de aviso compartidos y exclusivos por recurso» |
| Implementación de prueba | Paso **R0** antes de R1: fila de `organizations` de la organización del actor. `FOR SHARE` para F1, F7 y TURN_END; `FOR NO KEY UPDATE` para E8a, C1, C3, C4, C6, C7, C8, B3, B7, ARCHIVE y UNENROLL. Después, los mismos pasos R1–R12 de `rows`. | Cada paso Rn: `pocg_alock(n, claves, compartido)` toma `pg_advisory_xact_lock_shared(n, k)` (C) o `pg_advisory_xact_lock(n, k)` (X) en orden ascendente de `k = pocg_akey(id)` (32 bits de md5). En X, a continuación `SELECT … FOR NO KEY UPDATE` de la fila que se va a escribir. Ninguna sentencia toma ya `FOR SHARE`. |
| Carga de inanición (pgbench) | La primera sentencia de F1 ya era `organizations FOR SHARE`, que es la compuerta; el sondeo F7 la añade. | Mismas sentencias con bloqueos de aviso compartidos (`starvation_scripts/*.sql`). |

## 2. Análisis por criterio

### 2.1 Garantías de exclusión y compatibilidad
- **Compuerta.** Todo cambio de estado de una organización excluye a cualquier otro cambio de estado y a todo el chat de esa
  organización, aunque no compartan ningún recurso. Es estrictamente más fuerte de lo necesario, y por eso las mutaciones «E8a sin R3» y
  «sin R4» **no se detectan**: R0 ya serializa el par. Chat con chat sigue siendo compatible. Como se conservan R1–R12, la corrección no
  depende solo de R0.
- **Aviso.** La misma matriz que `rows` por recurso: compartido-compartido compatible y exclusivo con todo lo demás, en el gestor de bloqueos
  pesados. No están ligados a filas: solo protegen el código que los toma. Por eso una ruta que olvide su bloqueo queda desprotegida sin
  que nada lo avise, y las mutaciones sí lo detectan (E8a sin R3 en CON-36/37/38/40, sin R4 en CON-39), igual que con `rows`. Las FK
  siguen tomando `FOR KEY SHARE` sobre la fila padre, que es compatible con el `FOR NO KEY UPDATE` de los X.

### 2.2 Riesgo de inanición
- **Compuerta.** Implementada como define §3.1 (compartida/exclusiva), es un bloqueo **de fila** compartido: el mismo mecanismo que
  produce la inanición de `rows`, y además el conjunto de poseedores compartidos es **todo el chat de la organización**, no solo el del
  estudiante o la clase afectados. Era previsible que empeorara, pero no se supuso: se midió con C9-7.
- **Aviso.** En el gestor de bloqueos pesados, una petición que entra en conflicto con el modo de alguien **que ya espera** se pone en cola
  detrás de él (FIFO por conflicto). Así, un X en cola no puede ser adelantado indefinidamente por nuevos compartidos, y su espera queda
  acotada por la duración de las transacciones que ya poseían el recurso. Esta propiedad es del gestor de bloqueos; **no se dio por
  supuesta**, se midió con C9-7 (W = 8, 32 y 128, 1.000 intentos, dos semillas). Excepción conocida: quien ya posee un bloqueo sobre el
  mismo objeto puede adelantarse en la cola. Las operaciones de PoC-G toman cada clave una sola vez.

### 2.3 Posibilidad de interbloqueos
- **Compuerta.** R0 es siempre el primer bloqueo y es un único recurso por organización, así que no crea ciclos nuevos. C1 y B3 vuelven a
  tomar la misma fila en R1 (`FOR SHARE` mientras poseen `FOR NO KEY UPDATE` en la misma transacción): no hay conflicto consigo misma.
- **Aviso.** Se mantiene el orden global R1 < … < R9. Dentro de un paso se ordena por **clave**, no por id: dos ids que colisionen en la
  misma clave son el mismo recurso y no pueden invertir el orden. Los espacios de nombres por rango (ns = n) impiden colisiones entre
  tablas de rangos distintos; **R6 lo comparten `invitations` y `class_join_codes`** (corregido; véase `CLAVES_ADVISORY.md`). Bloqueos mixtos: las filas solo se bloquean en X, después del aviso X del mismo recurso, o por FK (`KEY SHARE`, compatible).
  J-expire bloquea filas de `help_turns` con `SKIP LOCKED`, sin esperar nunca. El detector de PostgreSQL ve los bloqueos de aviso: la
  prueba de interbloqueo deliberado con `advisory` construye el ciclo con `pg_advisory_xact_lock` y obtiene 40P01. Medido: C9-3 sobre
  todas las ejecuciones normales completas del mecanismo.

### 2.4 Cobertura de las operaciones que crean o modifican relaciones P1/P2
Ambas alternativas cubren las mismas operaciones de prueba que `rows`:
- P1, inscripciones y clases activas: E8a, C1, C3, C4, C6, C7, C8, B3, B7, ARCHIVE y UNENROLL.
- P2, turnos `reserved`: F1 y TURN_END.
- Lectores: F7.

J-expire queda fuera a propósito (véase `RESOLUCION_v035.md` §1.3). Lo que **no** cubre ninguna de las dos es una escritura que no pase por
estas funciones (SQL manual, migraciones, otras funciones futuras):
- Con la compuerta, esa escritura no toma R0 y además se salta las filas R1–R12.
- Con aviso, no toma el aviso, aunque sí sigue bloqueando filas si las actualiza. Contra el chat que ya no toma `FOR SHARE`, eso no protege nada.

Esto refuerza la acción 5 de D (revisión estática del inventario de 71 operaciones) como requisito para cualquiera de las dos.

### 2.5 Impacto en latencia y concurrencia
- **Compuerta.** Cada cambio de estado detiene el chat de toda la organización mientras se ejecuta, y espera a todo el chat en curso de la
  organización. Bajo carga de chat no llega a ejecutarse (§2.2). Todos los cambios de estado de una organización quedan serializados entre
  sí.
- **Aviso.** Hay un coste fijo por paso: una llamada a `pocg_alock` y el cálculo de claves. Con muchas claves crece con N (E8a con 200
  inscripciones), porque cada clave ocupa una entrada de la tabla de bloqueos (`max_locks_per_transaction`). Bajo contención, la equidad
  tiene un precio: mientras un X está en cola, las F1 que llegan después sobre el mismo recurso esperan detrás de él. Se mide con la sonda
  F1 de cada celda (latencia p50/p99/max), y el umbral de latencia de F1 sigue [PENDIENTE]. En la mezcla, el arnés Python hace menos
  operaciones por segundo con `advisory` que con `rows`, en parte por las llamadas adicionales.

### 2.6 Comportamiento con múltiples conexiones y transacciones
- **Compuerta.** Es un bloqueo de fila de transacción y se libera en COMMIT/ROLLBACK. Funciona igual con conexión directa y con un pooler en
  modo transacción. Cada chat añade su xid al multixact de la fila de organización, que es una fila caliente con presión sobre el SLRU de
  multixacts. Esto último no se midió [RIESGO A VALIDAR].
- **Aviso.** Se usan solo bloqueos `_xact_`, que se liberan al terminar la transacción y son compatibles con un pooler en modo transacción.
  Los de sesión **no** deben usarse: con pooler quedarían en la conexión física equivocada. Se ven en `pg_locks` como `locktype = 'advisory'`
  con (classid = ns, objid = clave), lo que es menos legible: hace falta una herramienta que traduzca clave → recurso.

### 2.7 Complejidad de implementación y mantenimiento
- **Compuerta.** Es la más simple: una sentencia por operación. Pero obliga a que **todas** las operaciones de la organización la tomen, y
  tiene la penalización de concurrencia de §2.5 y la inanición de §2.2.
- **Aviso.** Más piezas: espacio de nombres por tabla, función de clave, orden por clave, gestión de colisiones y una herramienta de depuración. El
  riesgo principal es olvidar un bloqueo, que deja la ruta sin protección y sin error visible. Se mitiga con la revisión estática, las
  pruebas de mutación y una única función auxiliar para todos los pasos.

## 3. Resultado experimental y recomendación
Véase `INFORME_v035.md` §3–§4, con las tablas completas en `results/v035/VERDICT.md`.
