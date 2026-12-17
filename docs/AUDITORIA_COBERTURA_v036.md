# Auditoría de cobertura v0.3.6 (mecanismo `advisory`, claves de 64 bits)

Commit auditado: `a7daefa403f83107e81b163e9246c5e1193fb62e` (árbol limpio; `source_tree_sha256 4144d503…`, `schema_sha256 78738a01…`).
PostgreSQL 16.15 **local**. Nada de esto valida Supabase, RLS, Edge Functions ni las funciones de producción, que todavía no existen.

## 0. Qué se audita y con qué fuente

La matriz (`coverage.SPEC` + `coverage.WRITES`) es la especificación. **No se usa como prueba de su propia exhaustividad.**
Cada pregunta se responde con al menos una fuente que no deriva de SPEC:

| Pregunta | Fuente independiente de SPEC | Herramienta | Resultado |
|---|---|---|---|
| ¿Toda ruta de salida de cada operación toma los bloqueos de la matriz? | Árbol sintáctico (AST) de `ops.py`: los `return` de cada `body()` y las asignaciones a `res` | `xaudit_dynamic.py` D1b | 42 rutas enumeradas, 42 con receta, 0 recetas sin ruta, 0 discrepancias en 30 repeticiones por ruta |
| ¿Las rutas que ocurren de verdad en la mezcla toman esos bloqueos? | `pg_locks` observado en la mezcla (30 000 operaciones, semilla 1001) | D1 | 0 discrepancias, 0 SQLSTATE |
| ¿Qué escribe cada operación? (INSERT/UPDATE/DELETE) | Disparador de **catálogo** (`pocg_wlog`) sobre **todas** las tablas del esquema, con atribución por `xid` | D6 | 32 752 filas registradas, 10 331 operaciones atribuidas; para las 16 clases de operación, escrituras observadas = declaradas; 0 no declaradas; 0 declaradas sin observar |
| ¿Hay escrituras de columnas P1/P2 fuera de una operación inventariada? | Columnas P1/P2 extraídas de las consultas de `verify._Q` y del código de `E8a.body`, no de SPEC | D6 | 0 hallazgos. El control negativo (UPDATE «rogue» de `class_enrollments.status`) **se detecta** |
| ¿Qué escrituras hay en el código fuente y quién las cubre? | Escaneo estático de todos los `INSERT/UPDATE/DELETE/TRUNCATE` del repositorio, clasificadas una a una | `xaudit_static.py` | 81 escrituras, todas clasificadas, 0 discrepancias de orden entre código y SPEC; 15 operaciones con `orden_igual=True` |
| ¿La carga pgbench (inanición) hace lo mismo que la operación Python? | Reproducción de cada script en una sesión auditada | D2b, D2c | Mismo conjunto de bloqueos (6/6); con la guardia activa, 1600 transacciones, 0 fallos |
| ¿Algún bloqueo se toma dentro de un bloque EXCEPTION o un SAVEPOINT? | Escaneo de funciones `sql/` y de `ops.py` | `coverage.static_checks` (etapa `coverage`) | 0 casos. TX-5 demuestra que, si los hubiera, el bloqueo se liberaría |

Evidencia: `results/v036/posterior/20261216-192101/posterior.json` (y `environment.json`), `tools/out/xaudit_static.json`,
`results/v036/advisory_pass{1,2}/coverage.jsonl`. Las verificaciones posteriores **no forman parte** de la batería formal.

## 1. Operaciones que escriben P1/P2 (inventario del modelo)

| Op. | Escrituras observadas (D6) | Bloqueos (orden) |
|---|---|---|
| E8a estudiante | `class_enrollments` UPDATE, `memberships` UPDATE | R3 X · R4 C clases · R6.1 X invitaciones · R7 X inscripciones · HOLD · reloj |
| E8a profesor | `memberships` UPDATE | R3 X · R6.1 X |
| C1 | `classes` INSERT | R1 C · R3 C |
| C3 / C4 | `classes` UPDATE | R3 C titular · R4 X |
| C6 | `class_enrollments` INSERT, `class_join_codes` UPDATE | R1 C · R3 X · R4 C · R6.2 X · HOLD · reloj |
| C7 | `class_enrollments` INSERT | R3 C · R4 C |
| C8 / UNENROLL | `class_enrollments` UPDATE | R3 X · R4 C · R7 X |
| B3 | `class_enrollments` INSERT, `invitations` UPDATE | R1 C · R3 X · R4 C · R6.1 X |
| B7 | `profiles`, `memberships`, `invitations` UPDATE; `class_enrollments` INSERT | R2 X · R3 X · R4 C · R6.1 X |
| **M1 / M1_class** (nuevo) | `memberships` INSERT/UPDATE; `class_enrollments` INSERT | R1 C · R3 X ranura (sub 0) · R3 X {descubierta, nueva} · [R4 C] |
| ARCHIVE | `classes` UPDATE | R4 X |
| F1 | `conversations` INSERT, `help_turns` INSERT | R1 C · R3 C · R4 C · R5 C · R7 C · R8 X · reloj |
| TURN_END | `help_turns` UPDATE | R9 X |
| J-expire | `help_turns` UPDATE (`reserved`→`expired`, solo vencidos) | Ninguno; excepción justificada (RESOLUCION_v035 §1.3), con regla propia en la guardia |
| F7 | sin escrituras P1/P2 (solo lectura) | R3 C · R4 C |

### Operaciones reales de alta de membresía (K-2)

A2, A4-reactivar, B3, B5, B7, C6 y C8 están inventariadas en `DECISIONES_v036.md` §2.1. El modelo las cubre así:
- B3, C6 y A4-reactivar: su parte «crear o reactivar» la modela **M1**.
- B7 y C8: ya existían.
- A2 y B5: **no están implementadas** como operaciones. Sus inserciones aparecen en D6 como escrituras de la conexión
  auxiliar `xaudit-fx`, fuera del protocolo (ver §3).

## 2. Guardia de escritura (default-deny)

`sql/guard_advisory.sql`:
- Instala un disparador de fila (INSERT/UPDATE/DELETE) y otro de sentencia (TRUNCATE) en **todas** las tablas del esquema.
- Rechaza con `PX001` toda escritura sin regla, y también todo DELETE.

Resultados:

| Prueba | Pasada 1 | Pasada 2 |
|---|---|---|
| Escrituras rechazadas como se esperaba / esperadas | 111/111 | 111/111 |
| Omisiones de un bloqueo detectadas | 150/150 | 150/150 |

La guardia cierra los huecos de v0.3.5, que permitía UPDATE de `conversations` y no tenía reglas para INSERT de
`memberships`, `invitations` y `class_join_codes`.

**Límites de la guardia (no son garantías del protocolo):**
- Solo actúa con `pocg.guard = on`. Es una herramienta de prueba, no un mecanismo de producción.
- Comprueba que el bloqueo **está tomado** en el momento de la escritura, no que se tomó **antes de leer** lo que decidió
  la escritura. El orden «bloquear y después leer» lo comprueban la auditoría `pg_locks` y las pruebas deterministas, no
  la guardia.
- No cubre DDL ni escrituras con `session_replication_role = replica` (que desactiva los disparadores). Tampoco
  impide que un superusuario la desinstale.
- Las escrituras de la conexión auxiliar `fx` del arnés pasan sin guardia a propósito; quedan registradas y clasificadas
  por D6 y por `xaudit_static`.

## 3. Hallazgos de la auditoría

1. **Sin hallazgos que bloqueen la aprobación local.**
   - D1, D1b, D2, D5/D5b y D6: PASS.
   - Auditoría estática: 0 discrepancias.
   - Etapa `coverage` de las dos pasadas: V-ADV-1 aprobado.
2. **Escrituras de membresías fuera del protocolo en el modelo (limitación, no defecto del protocolo).**
   - D6 registra `xaudit-fx|memberships|INSERT` (1685 con `user_id`) y `memberships|UPDATE|user_id` (300).
   - Corresponden a la creación del mundo inicial y a cuentas aprovisionadas, que simulan B5/A2.
   - En el producto real esas inserciones **deben** pasar por la regla de la guardia: ranura R3 X y R3 X del id nuevo.
   - Se clasifica como limitación porque B5 y A2 no tienen operación propia en el arnés. Aplica igual a cualquier SQL
     manual o migración (RIESGOS §16).
3. **Criterio antiguo de J-expire (A-2) confirmado como artefacto de la comprobación.**
   - Con 1 turno vencido cada 1 ms, el criterio antiguo daba «pendientes» falsos en 138 de 200 rondas; el nuevo en 0.
   - Con 1 cada 40 ms: 3 rondas frente a 0.
4. **Coste de la guardia** (solo informativo): E8a p50 2,27 → 3,07 ms; C3 1,03 → 1,48 ms.
