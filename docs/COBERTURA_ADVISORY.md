# Cobertura del protocolo de bloqueos de aviso (mecanismo `advisory`)

Verificaciones pedidas el 2026-12-16 08:05, antes de la batería formal de `advisory`. Todo se ejecuta en PostgreSQL 16.15 **local**
con SQL de prueba. No valida Supabase ni las funciones reales: el inventario de producción (54 + 17 = 71 operaciones) sigue
necesitando la revisión estática de la acción 5 de D.

Implementación: `pocg/coverage.py` (etapa `coverage`), `sql/guard_advisory.sql` (guardia de escritura) y `pocg/behaviors.py` (J-1..J-6).
Evidencia: `coverage.jsonl` y `behaviors.jsonl` de cada `results/v035/advisory_pass<n>/`, con su resumen en `VERDICT.md` (V-ADV-1..3).

## 1. Matriz de cobertura

P1 = inscripciones `active`/`pending` en clases `active` (estudiante) o clases `active` de las que es titular (profesor).
P2 = turnos `reserved` vigentes. C = `pg_advisory_xact_lock_shared(ns, clave)`, X = `pg_advisory_xact_lock(ns, clave)`, con
ns = número de rango y clave = `pocg_akey(id)`. Todos los bloqueos son **de transacción**.

La matriz es una **especificación**: está transcrita de las secuencias de bloqueo de C.5 en `coverage.SPEC`, no extraída del código.
La auditoría compara contra ella lo que cada operación toma realmente.

| Operación | Efecto sobre P1/P2 | Bloqueos obligatorios (en orden) | Escrituras y regla de la guardia |
|---|---|---|---|
| **E8a** (estudiante) | Elimina P1 residual (K-7: inscripciones a `removed`); anonimiza | R3 X miembro · R4 C clases de sus inscripciones · R6 X sus invitaciones · R7 X sus inscripciones | `UPDATE class_enrollments`: R7 X inscripción + R3 estudiante · `UPDATE memberships`: R3 X |
| **E8a** (profesor) | Lee P1 (clases activas); anonimiza | R3 X miembro · R6 X sus invitaciones | `UPDATE memberships`: R3 X |
| **C1** crear clase | Crea P1 de profesor | R1 C org · R3 C titular | `INSERT classes`: R3 titular |
| **C3** desarchivar | Crea P1, porque la clase vuelve a estar activa para el titular y los inscritos | R3 C titular · R4 X clase | `UPDATE classes`: R4 X + R3 titular |
| **C4** reasignar | Crea P1 del nuevo titular | R3 C nuevo titular · R4 X clase | `UPDATE classes`: R4 X + R3 titular |
| **C6** canjear código | Crea P1 (`pending`) | R3 X estudiante · R4 C clase · R6 X código | `INSERT class_enrollments`: R3 + R4 · `UPDATE class_join_codes`: R6 X |
| **C7** añadir estudiante | Crea P1 (`active`) | R3 C estudiante · R4 C clase | `INSERT class_enrollments`: R3 + R4 |
| **C8** aprobar inscripción | Modifica P1 (`pending` → `active`) | R3 X estudiante · R4 C clase · R7 X inscripción | `UPDATE class_enrollments`: R7 X + R3 |
| **B3** aceptar invitación | Crea P1 | R1 C org · R3 X estudiante · R4 C clase · R6 X invitación | `INSERT class_enrollments`: R3 + R4 · `UPDATE invitations`: R6 X |
| **B7** activar con clase | Crea P1 y activa la membresía | R2 X perfil · R3 X estudiante · R4 C clase · R6 X invitación | `UPDATE profiles`: R2 X · `UPDATE memberships`: R3 X · `INSERT class_enrollments`: R3 + R4 · `UPDATE invitations`: R6 X |
| **F1** reservar turno | Crea P2 | R1 C org · R3 C estudiante · R4 C clase · R5 C actividad · R7 C inscripción · R8 X conversación | `INSERT conversations`: R3 · `INSERT help_turns`: R8 X + R3 |
| ARCHIVE (aux.) | Elimina P1 (archiva la clase) | R3 C titular · R4 X clase | `UPDATE classes`: R4 X + R3 titular |
| UNENROLL (aux.) | Elimina P1 | R3 C estudiante · R4 C clase · R7 X inscripción | `UPDATE class_enrollments`: R7 X + R3 |
| TURN_END (aux.) | Elimina P2 (cierra el turno) | R8 X conversación · R9 X turno | `UPDATE help_turns`: R9 X |
| F7 (aux., lectura) | Ninguno | R3 C estudiante · R4 C clase | No escribe |
| **J-expire** | Saca de P2 un turno **ya vencido**, que ya no contaba | Ninguno (justificado en `RESOLUCION_v035.md` §1.3) | Única transición permitida sin bloqueo: `reserved` con `expires_at <= now()` → `expired` |
| Cualquier `DELETE` | Ninguna operación borra | — | La guardia rechaza todo `DELETE` en tablas de P1/P2 |

## 2. Comprobación automatizada de cobertura

Son cuatro mecanismos complementarios, porque ninguno basta por sí solo:

1. **Exhaustividad** (`COV-static`). Toda subclase de `Op` de `pocg/ops.py` debe tener su entrada en `SPEC`. Una operación nueva sin
   especificar hace fallar la prueba.
2. **Auditoría por `pg_locks`** (`COV-audit <op> completo`). Cada operación se ejecuta en una sesión real sobre un estado en el que llega
   a escribir.
   - En su punto de retención, con todos sus bloqueos tomados, se leen sus bloqueos de aviso concedidos en `pg_locks` y se comparan,
     **recurso a recurso**, con `SPEC`. El modo debe ser suficiente: X exige `ExclusiveLock`, y C se cumple con `ShareLock` o `ExclusiveLock`.
   - Tras COMMIT o ROLLBACK no debe quedar ningún bloqueo.
3. **Omisión de cada bloqueo** (`COV-audit <op> omitido:Rn`). Para cada operación y cada rango de su fila de la matriz, se ejecuta la
   operación **sin** ese rango.
   - La auditoría debe detectar la omisión en todos los casos.
   - La **guardia** debe además impedir la escritura (SQLSTATE `PX001`, transacción deshecha) en los 29 casos en que ese rango protege una
     escritura de la operación (`GUARD_EXPECTED`).
   - Los rangos restantes protegen lecturas u orden. Por ejemplo, el R4 C de E8a frente a C3: su omisión no produce una escritura sin
     bloqueo, así que solo puede detectarla la auditoría. Por eso existen las dos comprobaciones.
4. **Guardia de escritura en toda la batería** (`sql/guard_advisory.sql`). Con `advisory`, las sesiones de operaciones del arnés corren
   con `pocg.guard = on`: T1 y T2 en deterministas, carrera, mutaciones e INT-19, y los 16 trabajadores de la mezcla.
   - Cualquier escritura en `class_enrollments`, `classes`, `memberships`, `profiles`, `invitations`, `class_join_codes`, `conversations`
     o `help_turns` sin el bloqueo exigido aborta con `PX001`, y eso cuenta como FALLO.
   - Así, «ninguna operación escribe sin su bloqueo» se comprueba en las 4.400 + 110.000 + 2 × 30 min de cada pasada, no solo en la
     prueba dedicada.
   - **Excepción documentada:** las sesiones medidas de inanición corren sin guardia, para no alterar los tiempos (la consulta a
     `pg_locks` cuesta). Ejecutan el mismo código que se audita.

Las mutaciones de E.7 (E8a sin R3 o sin R4) siguen ejecutándose. Con la guardia, «E8a sin R3» falla con `PX001` en los escenarios en
que E8a llega a escribir.

## 3. Naturaleza transaccional (TX-1..TX-9)

El protocolo usa **solo** `pg_advisory_xact_lock[_shared]`. `COV-static` falla si cualquier fuente del arnés usa una variante de sesión;
la única excepción es TX-9, que lo hace a propósito como contraste.

| Prueba | Qué se comprueba |
|---|---|
| TX-1 | Excluye mientras la transacción vive y se libera en COMMIT. |
| TX-2 | Se libera en ROLLBACK. |
| TX-3 | Tras un error SQL, la transacción abortada **conserva** el bloqueo hasta su ROLLBACK, y después se libera. |
| TX-4 | Si una operación real lanza una excepción (E8a sin R3 → `PX001`), el arnés deshace la transacción y no queda ningún bloqueo. |
| TX-5 | En una subtransacción deshecha (`ROLLBACK TO SAVEPOINT` o bloque `EXCEPTION` de plpgsql), el bloqueo **se libera**. Si la subtransacción se confirma (`RELEASE`), el bloqueo pasa a la transacción padre. **Implicación para producción:** tomar los bloqueos fuera de bloques `EXCEPTION`; si no, un error capturado los soltaría en silencio a mitad de la operación. |
| TX-6 | Cancelar a quien espera da `57014`. Los bloqueos que ya tenía siguen hasta su ROLLBACK, y la petición cancelada no queda en la cola. |
| TX-7 | Cancelar a quien ejecuta con el bloqueo tomado da `57014`, y el bloqueo se libera en el ROLLBACK. |
| TX-8 | Si se termina la conexión (`pg_terminate_backend`), el bloqueo se libera. |
| TX-9 | Contraste: un bloqueo de **sesión** sobrevive al COMMIT. Por eso está prohibido; además, con un pooler en modo transacción quedaría en otra conexión física. |

## 4. Colisiones de clave

**Argumento.** La clave es una función determinista del id: un mismo recurso da siempre la misma clave, así que dos transacciones que
necesitan excluirse sobre él piden el mismo bloqueo. Una colisión solo puede hacer que **dos recursos distintos compartan bloqueo**.
Eso **añade** conflictos y **nunca quita** uno, así que no puede omitir una exclusión necesaria. Además:
- Dentro de un paso, `pocg_alock` deduplica y ordena por clave, de modo que dos recursos que colisionan se toman una sola vez y en el
  mismo orden en todas las transacciones.
- Entre pasos, el orden lo fija el rango.
- Entre tablas de rangos distintos no hay colisión posible, porque cada rango tiene su propio espacio de nombres. **Corrección:** R6 lo comparten `invitations` y `class_join_codes`, así que entre esas dos sí puede haberla (solo añade serialización; verificación posterior D4 y `CLAVES_ADVISORY.md`).

**Demostración experimental.** Se buscan pares de uuid v4 distintos con la misma clave mediante una búsqueda determinista por semilla.
En `full` se generan unos 5,8 millones de uuid para obtener más de 2.860 pares. Cada par se usa una sola vez, con ids nuevos por iteración.

| Prueba | Qué demuestra |
|---|---|
| COL-0 | La clave calculada en Python coincide con `pocg_akey` en el servidor, y los pares colisionan en el servidor. |
| COL-2 | La misma clave en espacios de nombres distintos (R3 frente a R4) no se bloquea. |
| **CON-39-col** (deterministas A/B × 200 y carrera × 1.000) | S1 inscrito en dos clases archivadas, K2 y K3, cuyas claves colisionan. El paso R4 de E8a toma **una** clave para las dos, y C3 sobre K2 sigue excluido: los resultados coinciden con CON-39 (A: `DEFERRED(active_enrollment)`/`OK`; B: `ANONYMIZED`/`OK`), con V1–V6 vacías y bloqueo observado en R4. |
| **CON-37a-col** (deterministas A/B × 200 y carrera × 1.000) | S2 colisiona con S1. C7(S2) no comparte ningún recurso con E8a(S1), pero comparte clave: se **observa** una contención falsa (bloqueo en R3). Los resultados no dependen del orden y V1–V6 quedan vacías. En la carrera, el orden se deduce de las marcas de commit, porque los dos órdenes dan el mismo par. |
| COL-4 (× 1.000) | Dos transacciones toman en un paso `{c, a}` y `{b, c}`, con ids en orden inverso y a/b en colisión. Con el orden por clave: 0 interbloqueos. |

**Impacto en concurrencia.** Una colisión serializa dos recursos sin relación de la misma tabla. El número esperado de pares en colisión
con n filas es aproximadamente n² / 2³³: unos 1,2 con 100.000 filas y unos 116 con un millón. El efecto es una espera innecesaria,
limitada por la duración de la transacción del otro recurso. Nunca causa corrupción ni interbloqueo. Si el volumen real lo hiciera
relevante, la clave podría ser de 64 bits (`pg_advisory_xact_lock(bigint)` con un hash de tabla e id). Eso no se ha probado aquí
[PENDIENTE].

## 5. J-expire: verificaciones añadidas

| Prueba | Qué comprueba |
|---|---|
| J-1 | Idempotencia y alcance: solo pasan a `expired` los `reserved` vencidos. Los vigentes, `committed` y `released` (también vencidos) no se tocan, así que nunca se sobrescribe un cierre válido. |
| J-2 | Dos instancias simultáneas transicionan conjuntos disjuntos y no esperan. |
| J-3a / J-3b | Frente a TURN_END, gana exactamente una transición. |
| **J-4** (× 1.000 en carrera libre) | TURN_END frente a J-expire sobre un turno vencido. En cada iteración, o bien `TT=OK, J no lo toca, final committed`, o bien `TT=NOT_RESERVED, J lo expira, final expired`. Nunca los dos. |
| **J-5** | P2 no depende del job: E8a anonimiza igual con el turno vencido sin marcar que con el job ya ejecutado, y se aplaza con un turno vigente. V1–V6 quedan vacías. |
| **J-6** | Recuperación de lo que `SKIP LOCKED` deja pendiente. Con 2.500 vencidos y 10 retenidos por otra transacción, la pasada transiciona el resto sin esperar y deja los 10. Cuando el que retenía termina, la pasada siguiente los recupera y una tercera no cambia nada. La latencia máxima de recuperación es el intervalo del job más la duración de la transacción que retenía la fila. |
| Mezcla | Al parar cada ejecución de 30 min se cuentan los vencidos aún `reserved` (pendientes), se ejecuta una pasada final y debe quedar 0. |

La guardia también impone que la única escritura sin bloqueo sobre `help_turns` sea `reserved` vencido → `expired`.

---

> **v0.3.6:** esta matriz es la de v0.3.5 (claves de 32 bits, sin M1). La vigente está en `DECISIONES_v036.md` §2–§4 y en
> `AUDITORIA_COBERTURA_v036.md` §1 (matriz con M1, subespacios R3 sub 0 y sub 1 y R6 sub 1 y sub 2, escrituras observadas
> por D6), y en el código `coverage.SPEC` / `coverage.WRITES` del commit a7daefa.
