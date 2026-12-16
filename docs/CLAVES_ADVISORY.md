# Espacio de claves de los bloqueos de aviso y colisiones (punto 3 del pedido de 2026-12-16 08:52)

PostgreSQL 16.15 local. Esto describe el SQL de **prueba** de PoC-G (`sql/schema.sql`, `pocg/ops.py`, `pocg/starvation.py`).

## 1. Construcción de la clave

| Elemento | Valor |
|---|---|
| Función | Solo `pg_advisory_xact_lock(int4, int4)` y `pg_advisory_xact_lock_shared(int4, int4)`, a través de `pocg_alock` o, en pgbench, directamente. Siempre la forma de **dos enteros de 32 bits** y siempre **de transacción**. |
| Etiqueta del bloqueo | `(base de datos, key1, key2, 2)`. En `pg_locks` aparece como `locktype='advisory'`, `database = OID de la BD`, `classid = key1`, `objid = key2` (sin signo) y `objsubid = 2`. El `objsubid = 2` distingue esta forma de la de un `bigint` (`objsubid = 1`), así que no puede chocar con bloqueos de aviso de 64 bits que use otro código. Los bloqueos no se comparten entre bases de datos. |
| key1: espacio de nombres | Número de rango de la tabla: R1 organizations, R2 profiles, R3 memberships, R4 classes, R5 assignments, **R6 invitations y class_join_codes**, R7 class_enrollments, R8 conversations, R9 help_turns. Hay 9 valores. |
| key2: clave del recurso | `pocg_akey(id) = ('x' ‖ substr(md5(id::text), 1, 8))::bit(32)::int`. Son los 32 primeros bits del md5 del texto canónico del uuid (minúsculas, con guiones), interpretados como entero con signo. El tipo `uuid` normaliza la entrada, de modo que la misma fila da la misma clave venga de donde venga. En Python, `coverage.akey_py` hace el mismo cálculo; COL-0 comprueba que coinciden. |
| Espacio efectivo | 2³² claves por espacio de nombres; 9 × 2³² en total (unos 35 bits). Un uuid v4 tiene 122 bits aleatorios, así que cada clave corresponde a unos 2⁹⁰ uuid posibles: la correspondencia es de muchos a uno por diseño. |
| Orden de adquisición | Primero por rango (R1 < … < R9, igual que en v0.3.4) y, dentro de un paso, por clave ascendente y sin duplicados (`pocg_alock`). |

**Corrección respecto a la documentación anterior.** `MECANISMOS.md` §2.3 y `COBERTURA_ADVISORY.md` §4 decían que el espacio de
nombres por tabla impedía colisiones entre tablas. No es exacto: **R6 lo comparten `invitations` y `class_join_codes`**, porque el plan de
C.5 les asigna el mismo rango. Entre esas dos tablas una colisión es posible. Solo añade serialización, y la verificación posterior D4 la
demuestra. La auditoría estática (`tools/xaudit_static.py`) confirma que es el único espacio compartido y que cada tabla se bloquea siempre
con el mismo rango.

## 2. Por qué una colisión no puede romper la exclusión

Dos operaciones **deben** excluirse cuando bloquean el **mismo recurso** (misma tabla, mismo id) en modos que entran en conflicto.
Entonces calculan la misma etiqueta, porque:
1. La tabla determina el rango de forma única. Lo comprueba estáticamente `table_rank_in_code`: cada tabla aparece con un solo rango en
   todo el código, y los scripts de pgbench usan los mismos números.
2. La clave es una función determinista del id, y todo el código la calcula con la misma función SQL `pocg_akey`.

Por tanto, el mismo recurso da la misma etiqueta y el gestor de bloqueos impone el conflicto. La implicación contraria no se cumple:
la misma etiqueta puede venir de recursos distintos (una colisión). Eso solo **añade** conflictos. Una colisión no puede hacer que dos
operaciones que deberían excluirse usen claves diferentes. Para que eso ocurriera, una ruta tendría que calcular la clave de otra forma
o asignar otro rango a la tabla, y la auditoría estática, la auditoría por `pg_locks` (V-ADV-1) y su versión de todas las rutas (D1)
descartan las dos cosas en el código auditado.

**Interbloqueos.** Todas las operaciones adquieren en el orden total (rango, clave). Dos recursos que colisionan son, a efectos del
gestor, el mismo recurso, y aparecen en la misma posición de ese orden en todas las transacciones, así que una colisión no puede crear
un ciclo. COL-4 lo comprueba: 1.000 pares con ids en orden inverso y una colisión dentro del conjunto, 0 interbloqueos.

## 3. La estimación n²/2³³: qué es n y cuándo importa

- **n** = número de recursos **distintos** de un mismo espacio de nombres: filas de esa tabla, o suma de las dos tablas en R6. Con una
  función de 32 bits que se comporta como uniforme, cada par de recursos colisiona con probabilidad 2⁻³². El número esperado de
  **pares en colisión** es C(n, 2)/2³² = n(n−1)/2³³ ≈ **n²/2³³** (paradoja del cumpleaños).

| n (filas de una tabla) | Pares en colisión esperados |
|---|---|
| 10.000 | 0,012 |
| 92.682 | **1**. Es la escala a partir de la cual cabe esperar al menos un par. |
| 1.000.000 | ≈ 116 |
| 10.000.000 | ≈ 11.600 |

La búsqueda determinista de la batería lo confirma: con 1 M de uuid encontró 133 pares (se esperaban ≈ 116), y con 5,8 M, 4.037
(≈ 3.920).

- **Qué representa.** Son pares **estáticos** de recursos que comparten bloqueo. Un par solo produce una espera cuando los dos recursos se
  bloquean **a la vez** en modos que entran en conflicto. Para una petición concreta, la probabilidad de un conflicto falso es de unos
  m/2³², donde m es el número de claves distintas de ese espacio retenidas o pedidas por otras transacciones en ese momento. Con
  m = 10.000 eso es unos 2,3·10⁻⁶ por petición. Cada conflicto falso cuesta como máximo la duración de la transacción del otro recurso
  (milisegundos en PoC-G).
- **Cuándo empieza a importar.**
  - A partir de unas 10⁵ filas por tabla ya existen pares en colisión. Cada uno acopla para siempre a esos dos recursos concretos (por
    ejemplo, dos estudiantes cuyas operaciones se serializan entre sí), pero el efecto solo se ve si ambos están activos a la vez.
  - Sería relevante si un recurso **muy caliente** colisionara con otro: todas las operaciones del segundo esperarían tras las del primero.
    Con 10⁶–10⁷ filas hay entre cientos y miles de pares, y la probabilidad de que alguno implique un recurso caliente deja de ser
    despreciable.
  - **Mitigación** [PENDIENTE de decisión, no probada aquí]: usar una clave de 64 bits (`pg_advisory_xact_lock(bigint)` con 64 bits de
    un hash de rango e id). Bajaría la cifra a n²/2⁶⁵: 1 par con unos 6·10⁹ filas. Cambia el orden por clave y obliga a repetir
    V-ADV-1..3 y C9-1..7.
