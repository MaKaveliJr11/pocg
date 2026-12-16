# PoC-G v0.3.6: análisis y decisiones antes de corregir

Base: commit `821d88b`. Su código de arnés es idéntico al de `dfd6c3e`, el de la batería formal v0.3.5.

Fuentes del producto consultadas:
- Documento maestro v0.3 §6.2–6.4: fichas A1–A5, B1–B8 y C1–C8.
- Parche v0.3.1 §3.1: secuencias de bloqueo.
- Parche v0.3.4 §2.1 y §2.4: filas de E8a, C1 y C3; inventario 54 + 17.

Todo lo que sigue se refiere a la prueba local (PostgreSQL 16.15). No valida Supabase.

---

## 1. K-1: E8a NOT_FOUND

**Hecho:** en v0.3.5, `Op.L` con `advisory` calcula las claves con `ARRAY(SELECT pocg_akey(id) FROM (<SELECT id … WHERE id=%s>))`.
Si la fila no existe, el array sale vacío y **no se bloquea nada**. Le pasa a todo paso «por id», no solo a E8a. D1b lo vio
en E8a porque es la única ruta que termina NOT_FOUND justo después de ese paso.

| | Opción A: bloquear por **parámetro** (la clave sale del id pedido, exista o no) | Opción B: cambiar la matriz (NOT_FOUND sin bloqueo) |
|---|---|---|
| Garantía | E8a(M) y cualquier transacción que cree o modifique M se serializan sobre la clave de M, **también cuando M todavía no existe**. Toda historia es equivalente a un orden serie observable en `pg_locks` | La corrección depende de un argumento externo: «nadie puede apuntar a un id antes de que se confirme», cierto mientras los ids los genere el servidor y no se reutilicen |
| Si la membresía M se crea a la vez | El alta toma R3 X sobre M antes de insertarla (§2). Si E8a llegó primero: el alta espera, E8a devuelve NOT_FOUND y el alta crea M. Si el alta llegó primero: E8a espera, ve M confirmada y decide sobre ella (ANONYMIZED o DEFERRED). Las dos órdenes son deterministas y quedan registradas | E8a no espera. Puede devolver NOT_FOUND aunque el alta confirme un instante después. Es serializable (E8a «antes»), pero **no se puede observar ni probar** con el arnés de bloqueos, porque no hay bloqueo que observar |
| Si cambiara el supuesto (ids reutilizados, entregados al cliente antes de confirmar, restaurados de una copia) | Sigue siendo correcto | Deja de ser correcto sin que ninguna prueba lo detecte |
| Coste | Ninguno: una clave más por paso, sin E/S. Bloquear una clave inexistente no impide nada a nadie que no la pida | Ninguno en ejecución, pero añade una excepción a la regla «bloquear primero, leer después» (v0.3.1 §3.1) |
| Regla resultante | Todo paso «por id» bloquea **el parámetro**. Los pasos «por conjunto» (clases de M, inscripciones de M, invitaciones de M) siguen derivando las claves de una lectura previa. Eso es «descubrir sin bloquear, revalidar bloqueando», y es seguro porque **añadir un elemento al conjunto exige un bloqueo sobre M (R3) que E8a ya tiene en X**. Lo comprueba la guardia en cada INSERT | La matriz necesitaría una fila especial por resultado |

**Decisión: opción A.**
- Es la única de las dos con una garantía comprobable de forma determinista.
- No cambia la matriz.
- Elimina la clase entera de defectos, no solo el caso E8a.

Para que la ruta NOT_FOUND sea comprobable en el orden B, E8a ahora **retiene** (HOLD) en todas sus salidas tempranas, que
están después de R3. No cambia ninguna sentencia SQL.

Pruebas:
- **K1-NF**: determinista A/B × 200 y carrera × 10 000. E8a sobre un id que un alta concurrente está creando.
  - Orden B: el alta debe observarse bloqueada en R3 por E8a.
  - Con la regla antigua (mutación `MUT-K1`), el bloqueo esperado no aparece y la prueba falla. Así se demuestra que la
    prueba distingue la corrección.
- **D1b ampliado**: todas las rutas de rechazo enumeradas por AST, no solo cinco.

## 2. K-2: alta y reactivación de membresías

### 2.1 Operaciones reales que crean o reactivan una membresía

| Op. | Qué hace con `memberships` | Secuencia de v0.3.1 §3.1 | Problema |
|---|---|---|---|
| A2 `create_organization_request` | Inserta la membresía del creador en una organización **nueva** | Ninguna (solo inserta) | Nadie puede referenciar la organización ni la membresía antes del COMMIT. Sin interacción con E8a |
| A4 `manage_membership` | Suspende, **reactiva** o retira | R3 X, R4 X, R7 X | Reactivar una membresía **anonimizada** la «resucitaría» (anonymized_at con status ≠ removed: violación V4) |
| B3 `accept_invitation` | «**Crea o reactiva** la membresía (active)» y, si es de clase, inscribe | R1 C, R3 X, R4 C, R6 X, R7 X | R3 X sobre **qué**: si la membresía no existe no hay fila que bloquear con `rows`. Dos altas simultáneas del mismo usuario no se excluyen |
| B5 `register_provisioned_students` | Crea perfil, membresía `pending` e invitación de activación | Ninguna | Cuentas recién creadas sin perfil ni membresías previas (validación de B5). Sin interacción concurrente posible con E8a sobre esas filas |
| B7 `finalize_activation` | `pending` → `active` | R2 X, R3 X, R6 X, R7 X | Debe rechazar una membresía anonimizada. La simplificada lo hace: exige `suspended` |
| C6 `redeem_class_code` (`code_with_approval` / `code_auto`) | «**Crea o reactiva** la membresía» (`pending` o `active`) y la inscripción | R1 C, R3 X, R4 C, R6 X, R7 X | El mismo de B3 |
| C8 aprobar | Activa también la membresía `pending` | R3 X, R4 C, R7 X | Debe rechazar una anonimizada. La simplificada exige `active` |

**Conclusión: «R1 C + R3 X» no basta.** La ruta crear-o-reactivar decide **qué fila** usar con una lectura por
`(organization_id, user_id)`. Sin un recurso bloqueable para ese par:

1. **Dos altas concurrentes del mismo usuario** (B3 y C6, o dos C6) leen «no existe» y las dos insertan. Sin índice único
   quedarían membresías duplicadas: E8a anonimizaría una y la otra seguiría activa. Con índice único, una de las dos
   falla con 23505, que es un error sin serializar.
2. **Reactivar frente a E8a.** El alta descubre la membresía M (retirada, sin anonimizar) y E8a la anonimiza antes de que
   el alta tome R3 X sobre M. Al relanzar bajo bloqueo, el alta tiene que ver `anonymized_at` y **no** reactivar. Si lo
   hiciera, el resultado sería V4. Además, si decide crear una membresía nueva, debe tener **ya** el bloqueo de ese id
   nuevo: tomarlo después rompería el orden.
3. Con `rows` no se puede bloquear una fila que no existe. Con `advisory` sí: la clave se toma del par.

### 2.2 Protocolo adoptado (operación M1 `acquire_membership`, núcleo común de B3, C6, A4-reactivar y B5)

```
R1 C  organización
R3 X  RANURA (organization_id, user_id)        ← recurso nuevo: subespacio 0 de R3
RD    descubrir: membresía viva (anonymized_at IS NULL) del par, si existe
R3 X  {membresía descubierta, id nuevo pre-generado}   (claves en orden ascendente)
HOLD
RD    releer bajo bloqueo: organización activa; membresía descubierta y su anonymized_at
      - viva y active                  → ALREADY_MEMBER
      - viva y removed/suspended       → REACTIVATED (UPDATE status)
      - inexistente o ya anonimizada   → CREATED (INSERT con el id nuevo)
      - organización no activa         → ORG_UNAVAILABLE
[opcional, B3 o C6 de clase] R4 C clase → RD clase activa → INSERT inscripción (R7, inserción)
```

- **Por qué la ranura va en R3 y antes que la membresía.** Con claves de 64 bits (§4), el subespacio forma parte de la
  clave: la ranura (sub 0) siempre ordena antes que cualquier membresía (sub 1). El orden total por clave se conserva sin
  inventar un rango nuevo.
- **Índice único parcial** `memberships(organization_id, user_id) WHERE anonymized_at IS NULL AND user_id IS NOT NULL`:
  - es la red de seguridad del punto 1;
  - con la ranura, nunca debería dispararse; si lo hace (23505), es un defecto del protocolo y la prueba falla;
  - permite que un usuario anonimizado vuelva a unirse con una membresía **nueva**.
- **Anonimizar es terminal.** Ninguna operación reactiva una membresía con `anonymized_at`. Lo comprueban M1 y B7/C8 en su
  relectura, y la vigila V4. La mutación `MUT-K2-reactivar-anonimizada` debe hacer saltar V4.
- **Guardia:** INSERT de `memberships` exige R1 C/X de la organización, R3 X de la ranura y R3 X del id nuevo.

### 2.3 Pruebas nuevas

| Id | T1 / T2 | Qué demuestra |
|---|---|---|
| K2-1 | E8a(M retirada) / M1(reactivar M + inscribir en K1) | A: M1 reactiva e inscribe, E8a `DEFERRED(active_enrollment)`. B: E8a anonimiza, M1 crea una membresía **nueva** e inscribe esa. V1–V7 limpias |
| K2-1b | Igual, sin clase | A: REACTIVATED y después ANONYMIZED. B: ANONYMIZED y después CREATED |
| K2-2 | M1 / M1, mismo usuario sin membresía | El primero CREATED, el segundo ALREADY_MEMBER; espera observada en la ranura; nunca 23505 |
| K1-NF | E8a(id nuevo) / M1(crea ese id) | Ver §1 |
| MUT-K2 | M1 sin ranura | En la carrera K2-2 aparece 23505 o un duplicado: se demuestra que la ranura es necesaria |

Invariante nueva **V7**: como mucho una membresía viva por (organización, usuario). La garantiza el índice; la consulta lo
comprueba igualmente.

### 2.4 Lo que queda fuera

B3 y C6 simplificados siguen modelando el camino «la membresía ya existe». El camino «crear» se ejercita con M1, que lleva
la inscripción opcional. A2, B5 y A4 no se implementan como operaciones propias:
- A2 y B5 solo insertan filas nuevas sin referencias previas, y la guardia rechaza cualquier INSERT que no tenga los
  bloqueos de M1.
- A4-reactivar es M1 sin alta.

Queda como [RIESGO A VALIDAR] para las funciones reales.

## 3. T-1, T-2, T-3: instante efectivo

Una función de esquema `pocg_clock()` devuelve `clock_timestamp()`. Las operaciones toman **un** instante `t` con una
sentencia **posterior** al último bloqueo, después del HOLD. Rutas revisadas: todas las de `ops.py` que leen o escriben
tiempo.

| Ruta | Antes | Ahora |
|---|---|---|
| E8a estudiante: P2, `anonymized_at`, `removed_at` de K-7 | `now()` de BEGIN | `t` tras R3, R4, R6 y R7 |
| E8a profesor: `anonymized_at` | `now()` | `t` tras R3 y R6 |
| C6: caducidad del código | `now()` | `pocg_clock()` tras R3, R4 y R6 |
| F1: `expires_at` | `now()` + 10 min | `t` + 10 min, con `t` tras R8 (su último bloqueo) |
| UNENROLL: `removed_at` | `now()` | `t` tras R7 (coherencia de marcas) |
| M1 | — | sin tiempo |
| J-expire | `now()` | **Sin cambio**, justificado: su transacción nunca espera (SKIP LOCKED), así que `now()` coincide con su instante efectivo hasta los microsegundos de la propia sentencia. Si hubiera desfase, sería en la dirección segura (expira menos). La guardia compara con el mismo `now()` |
| Comprobación final de la mezcla | `now()` posterior | Instante de referencia del job (A-2, §5) |

**Semántica del límite (T-P2-3).** Un turno está vigente en `t` si y solo si `expires_at > t`. Con `expires_at = t` exacto ya
no está vigente. V3 usa la misma comparación con `anonymized_at = t`.

Para probar el límite exacto, `pocg_clock()` acepta un instante fijo vía `pocg.fixed_clock`. **Solo** lo fija la prueba
T-P2-3, en su propia sesión. En el resto de la batería, incluida la medición, el parámetro no existe y
`pocg_clock() = clock_timestamp()`. D2 lo comprueba.

## 4. Claves de aviso: 32 o 64 bits

| Criterio | 32 bits (v0.3.5): `pg_advisory_xact_lock(int4 rango, int4 hash32)` | 64 bits: `pg_advisory_xact_lock(int8)` con `clave = (rango<<3 \| sub) << 56 \| hash56` |
|---|---|---|
| Contención falsa | Pares en colisión esperados ≈ n²/2³³ por rango: 1 con 92 682 recursos, 116 con 10⁶ | ≈ n²/2⁵⁷: con 10⁹ recursos, 0,007 pares. Despreciable a cualquier escala del producto |
| Escalabilidad | Empeora cuadráticamente | Sin límite práctico |
| Orden total de adquisición | Dos números (rango y clave): el orden global es «por rango y luego por clave», y lo impone el código | **Un solo número**: el orden por clave **es** el orden por rango y subespacio. La ranura (sub 0) precede a la membresía (sub 1) por construcción |
| Tablas que comparten rango (R6) | Comparten el espacio de claves: posible colisión entre invitación y código | Subespacio distinto (invitations sub 1, codes sub 2): sin colisión entre tablas |
| Compatibilidad entre operaciones | Mismos modos (compartido y exclusivo) | Iguales. Las formas int4×2 e int8 viven en espacios distintos de `pg_locks` (objsubid 2 frente a 1): **no se pueden mezclar**, y la migración es completa o no es |
| Auditoría en `pg_locks` | classid = rango, objid = hash | classid = 32 bits altos (rango y sub en el primer byte), objid = 32 bits bajos. Se decodifica igual de fácil |
| Coste del cambio | — | `pocg_akey`, `pocg_alock`, la guardia, el auditor, los scripts de pgbench y las pruebas de colisión. Ahora es barato; con el producto integrado, no |
| Pruebas de colisión | Colisiones reales encontrables (2³² claves) | Colisiones reales **no** encontrables (2⁵⁶). Las pruebas COL usan un esquema de prueba en el que `pocg_h56` se sustituye por una versión truncada a 20 bits. El código de las operaciones y de `pocg_alock` es el mismo; lo que se prueba (deduplicar, ordenar y que una colisión no quite exclusión) no depende del ancho |

**Decisión: migrar a 64 bits** con rango y subespacio en el byte alto. Se repiten todas las pruebas de cobertura,
transaccionales, de colisión, deterministas, de carrera, de mezcla y de inanición. No se reutiliza ningún resultado de
32 bits.

## 5. A-1 y A-2

- **A-1:**
  - `stage_mix` trunca **antes** de cada ejecución. Antes de lanzar los workers comprueba que las tablas están vacías tras
    la siembra y que V1–V7 están limpias. Si no, la ejecución es `INVALID_HARNESS`.
  - `stage_int19` trunca al terminar.
  - Regresión formal `A1-REG`:
    - INT-19 seguido de una mezcla corta;
    - el control negativo con el truncado anulado, que debe dar `INVALID_HARNESS` y nunca FAIL atribuido a operaciones;
    - un script con `--stages int19 mix` y la carrera reutilizada **del mismo commit**.
- **A-2:**
  - Cada lote de J-expire devuelve su instante de referencia `t_ref` (`now()` de su transacción).
  - **Criterio:** tras la pasada final, ningún turno `reserved` con `expires_at <= t_ref` del último lote.
  - Los turnos que vencen entre `t_ref` y el instante de la comprobación se registran, no son fallo.
  - Se guardan, por turno: id, `expires_at`, `t_ref`, `t_chk` y el estado antes y después de la pasada.
  - Nueva mezcla formal en las dos pasadas. Las mezclas de v0.3.5 **no** se reclasifican.

## 6. Guardia y auditoría independiente

- **Guardia de denegación por defecto.**
  - Hay un disparador en **todas** las tablas del esquema, obtenidas del catálogo.
  - Cualquier pareja (tabla, operación) sin regla da `PX001`: por ejemplo, UPDATE de `conversations`, que en v0.3.5 pasaba
    sin comprobación, o INSERT de invitaciones.
  - Un UPDATE que cambie columnas de identidad (`student_membership_id`, `class_id`, `conversation_id`, `organization_id`,
    `user_id`) también da `PX001`.
  - TRUNCATE queda bloqueado con un disparador de sentencia.
- **Auditoría de escrituras independiente de SPEC.**
  - Un disparador AFTER en todas las tablas del catálogo registra cada escritura (txid, tabla, operación, columnas
    cambiadas).
  - Se cruza con el xid de cada operación ejecutada y con las columnas que determinan P1/P2, extraídas del texto de V1–V7 y
    de las consultas de P1/P2, no de SPEC.
  - Además, un análisis estático lista **toda** sentencia INSERT/UPDATE/DELETE del código y la clasifica.
  - Cualquier escritor de columnas P1/P2 que no sea una operación de SPEC es un hallazgo.
- **EXCEPTION y subtransacciones.**
  - Se comprueba estáticamente que ninguna función plpgsql que tome bloqueos tenga bloque `EXCEPTION`.
  - Se comprueba que ninguna operación use `SAVEPOINT` ni `transaction()` anidada.
  - TX-5 sigue demostrando por qué importa.
- **Límites de la guardia** frente a garantías del protocolo: la guardia es un detector de prueba.
  - Solo actúa con `pocg.guard = on`.
  - No ve TRUNCATE de otras sesiones ni DDL.
  - No es un mecanismo de producción.
  - La garantía del protocolo la dan los bloqueos y su orden. La guardia solo prueba que el código los toma.
