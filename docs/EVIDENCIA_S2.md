# Evidencia S2: batería completa contra Supabase

**Resultado: PoC-G NO queda aprobada con la batería S2.** Las dos pasadas dan RECHAZADA por el criterio de Mezcla (C.10) y dejan INCONCLUSOS C9-3 y C9-7. Los demás criterios quedan APROBADOS en las dos pasadas.

## Entorno

- Proyecto Supabase `pocg-pruebas` (jtcozokrgvevddbfxttm), **PostgreSQL 17.12**, a través del pooler Supavisor (aws-2-us-east-1, Pool Size 44).
- Corrió en GitHub Actions (`.github/workflows/s2-bateria.yml`) por trozos encadenados. Resultados en la rama `s2-resultados`, `bateria/full_p1` y `bateria/full_p2`.
- Árbol del arnés (`source_tree_sha256`): `c2ef154f71dff404…`, el mismo en las 17 etapas de ambas pasadas. Durante la batería solo cambiaron CI y docs.
- Pasada 1: 24-dic 02:38 UTC a 25-dic ~22:00 UTC, semillas de mezcla 1001/1002. Pasada 2: 25-dic 19:01 UTC a 26-dic ~20:00 UTC, semillas 2002/2003.

**Corrección de etiqueta:** los `VERDICT.md` generados dicen "RECHAZADA en esta instancia local" e "Instancia PostgreSQL 16.15 local". Es un error del renderizador (`pocg/verdict.py`, texto fijo heredado de S1). Los datos son de Supabase PG 17.12. Donde dice "APROBADO (local)", léase "APROBADO (Supabase)".

## Criterios

| Criterio | Pasada 1 | Pasada 2 |
| --- | --- | --- |
| C9-1 invariantes V1-V6 | APROBADO | APROBADO |
| C9-2 bloqueo esperado en deterministas (4400/4400) | APROBADO | APROBADO |
| C9-3 0 interbloqueos 40P01 | INCONCLUSO (falta STARV-C3 W=32) | INCONCLUSO (igual) |
| C9-4 0 errores 55P03 en deterministas | APROBADO | APROBADO |
| C9-5 resultados según tabla C.6 | APROBADO | APROBADO |
| C9-6 INT-19 detecta las 5 corrupciones | APROBADO | APROBADO |
| C9-7 inanición E8a y C3 | INCONCLUSO (falta STARV-C3 W=32) | INCONCLUSO (igual) |
| Mezcla C.10 (2 ejecuciones de 30 min) | **RECHAZADO**: 2 + 3 errores 55P03 | **RECHAZADO**: 2 + 3 errores 55P03 |
| V-ADV-1/2/3, V-K1, V-K2, V-R, V-P, V-38 | APROBADO | APROBADO |
| V-I (339 casos x 200), V-T, V-A1 | APROBADO | APROBADO |

En las dos pasadas, todas las invariantes V1-V14 terminaron en 0 en todas las etapas, también en la mezcla. Los contadores de la mezcla cuadran (`counter_reconciliation.reconciles = true`), y hubo 0 errores del arnés y 0 resultados inesperados.

## Hallazgo 1: 55P03 en la mezcla (motivo del rechazo)

Hubo 5 cancelaciones por `lock_timeout` (30 s) en cada pasada, unas 1 por cada 100 mil operaciones, con semillas distintas:

| Pasada / ejecución | Operaciones de aplicación | Operaciones canceladas (55P03) | Segundo aproximado |
| --- | --- | --- | --- |
| p1 / run0 (1001) | 286,088 | UNENROLL, C7 | 657, 1188 |
| p1 / run1 (1002) | 294,901 | B3, C4, C7 | 540, 557, 1766 |
| p2 / run0 (2002) | 213,325 | C3, C4 | 996, 1043 |
| p2 / run1 (2003) | 216,323 | C4, UNENROLL, C4 | 370, 405, 902 |

La causa **no está determinada**. Que se repita casi igual en las dos pasadas indica un fenómeno reproducible, no un tropiezo aislado. Algo retiene un bloqueo más de 30 s. Los registros no guardan quién lo tenía. Hipótesis por verificar, sin orden de probabilidad:

1. Una espera entre dos conexiones del mismo trabajador (`mix-w{i}` y `mix-aux{i}`) que PostgreSQL no puede detectar como interbloqueo, y que solo resuelve el `lock_timeout`. Sería un artefacto del arnés.
2. Un poseedor del bloqueo atascado en la red o en el pooler.
3. Una retención larga real en alguna operación del diseño.

## Hallazgo 2: STARV-C3 W=32 pierde la conexión

En las dos pasadas, la misma celda termina INCONCLUSIVE con `SSL connection has been closed unexpectedly`, al abrir la sesión medida (`starvation.py:367`). Esa celda usa el modo `session` del pooler. W=128 usa modo `transaction` y pasa. Hipótesis por verificar: W=32 más las conexiones auxiliares supera el Pool Size 44 en modo `session`, y Supavisor cierra la conexión. Sería del entorno, no del diseño.

## Siguiente paso propuesto

Hacer una corrida de diagnóstico, con un cambio de arnés y por lo tanto un árbol nuevo, que:

- registre `pg_locks` y `pg_stat_activity` del poseedor cuando una espera pase de 5 s;
- pruebe STARV-C3 W=32 en modo `transaction` o con Pool Size mayor.

Con eso se decide si hay que cambiar el diseño o ajustar el entorno y repetir S2.

## Diagnóstico posterior (27 y 28-dic)

Se agregó a la mezcla un registro de diagnóstico (commit a91ddff), que no entra en el veredicto. Cada segundo anota las esperas de bloqueo de más de 3 s, con la cadena de quién bloquea, el estado de esa sesión, sus bloqueos y la operación del arnés. También anota las operaciones de más de 5 s vistas por el cliente.

| Corrida | Etapas | 55P03 | Esperas > 3 s | Operaciones > 5 s |
| --- | --- | --- | --- | --- |
| diag1 (28-dic 00:41 UTC) | mix, starvation | 0 en 467 mil operaciones | 0 | 0 |
| diag2 (28-dic 02:26 UTC) | int19, a1reg, race, mix | 1 + 3 en 407 mil operaciones | 32 + 22 | más de 200 + 200 (tope del registro); la mayor, 93 s |

**Causa del Hallazgo 1: el rendimiento de la instancia de Supabase se degrada, no el protocolo de bloqueos.** En las 54 esperas largas, quien bloquea:

- no espera ningún otro bloqueo (`pg_blocking_pids` vacío, sin cadena ni ciclo);
- está `active` ejecutando sentencias triviales que tardan segundos o decenas de segundos: `COMMIT`, `BEGIN`, `SELECT` por clave primaria, `UPDATE` de una fila;
- a veces lo hace con eventos `LWLock:WALWrite` o `LWLock:WALInsert`;
- tiene transacciones de 20 a 50 s que normalmente duran milisegundos.

Las operaciones canceladas son víctimas de esa lentitud. Con la base fresca (diag1) no pasa nada. Después de las 3.2 h de int19, a1reg y race (diag2), aparece:

- en la ejecución 0, a partir del minuto 13;
- en la ejecución 1, desde el primer segundo.

Esto coincide con el presupuesto de ráfaga de disco de las instancias chicas de Supabase. Según la [documentación](https://supabase.com/docs/guides/platform/compute-and-disk), las instancias hasta 2XL pueden pasar de su base durante periodos cortos gastando un presupuesto de E/S, y al agotarse vuelven a la base. Además, hasta Medium el CPU es compartido. La confirmación directa es la métrica "Disk IO balance" del panel de Supabase, que no se puede leer desde SQL.

**Causa del Hallazgo 2: el límite de conexiones del modo `session` del pooler.** Con STARV-E8a y STARV-C3 W=32 en modo `transaction` (`POCG_SUPA_TXN_WS=32,128`), las 6 celdas de inanición pasan.

**Consecuencia:** el diseño de bloqueos no muestra defectos. Pero en esta instancia el criterio "0 x 55P03 en la mezcla" mide el disco de Supabase y no el diseño. Para que S2 sea evidencia válida, la mezcla tiene que correr en una instancia que no se degrade. Las opciones están en la propuesta a Nacho del 28-dic.

## Segunda batería (full2), pasada 1: la mezcla con la base descansada (29-dic)

La mezcla corrió primero, después de ~28 h de descanso de la base (FIRST_STAGES).

- **Ejecución 0:** APROBADA, con 258,968 operaciones. Aun así, desde el minuto 8 hubo 30 esperas de más de 3 s y más de 200 operaciones de más de 5 s.
- **Ejecución 1:** RECHAZADA. Hubo 5 errores 55P03 y la mitad de las operaciones (135,698). La lentitud empezó desde el primer segundo.

La firma es la misma que en diag2: quien bloquea está `active` en sentencias triviales (`COMMIT`, `SELECT pocg_alock`, `UPDATE` de una fila) y casi nunca espera otro bloqueo. Las 6 celdas de inanición (W=8, 32 y 128) pasan, así que el Hallazgo 2 queda resuelto.

**Conclusión:** la instancia gratuita (Nano, CPU compartido) se degrada a los pocos minutos de carga sostenida, aunque empiece descansada. En diag1 no se degradó, así que el comportamiento varía. Con esta instancia, el criterio de la mezcla no se puede evaluar de forma confiable. Hace falta una instancia más grande para que S2 sea evidencia válida.

## Decisión (29-dic, Nacho)

[APROBADO] Empezar la construcción con **PoC-G condicional**. PoC-G NO está aprobada: falta repetir la mezcla (C.10) en una instancia que no se degrade, en plan Pro y con un servidor Large o mayor. Hasta que S2 pase completa (las 2 pasadas), **ninguna escuela real usa la plataforma**. Si la mezcla encuentra un defecto real, se corrige en el núcleo de bloqueos antes de ese momento.

## Segunda batería (full2), pasada 1 completa (30-dic)

La pasada 1 terminó el 30-dic a las 11:56 UTC, con 17 de 17 etapas, contra `pocg-pruebas` en Supabase (PostgreSQL 17.12, pooler Supavisor). La corrida se hizo en 6 trozos encadenados. El árbol del arnés fue el mismo en todas las etapas: entre los commits 804a3e6, e23415b y 6bdb1cf solo cambia `docs/EVIDENCIA_S2.md`; no cambian `pocg/`, `sql/`, `scripts/` ni `ci/`. Resultados en `s2-resultados:bateria/full2_p1/` (VERDICT.md, verdict.json).

- **Global: RECHAZADA, solo por la mezcla** (ejecución 1: 5×55P03, ya descrita arriba). En ambas ejecuciones, V1 a V14 dieron 0 violaciones.
- **Las demás etapas, aprobadas en esta pasada:**
  - comportamientos C1, deadlock deliberado y mutaciones E8a (validez del arnés);
  - C9-1 a C9-6;
  - C9-7 inanición: las 6 celdas, máximo 1.32 s;
  - V-ADV-1 a V-ADV-3, V-K1, V-K2, V-R, V-P, V-38, V-I, V-T, V-A1 y V-V13 (17 etapas auditadas).
- **Nota de redacción del arnés:** el encabezado de VERDICT.md dice "aprobado (local)" e "instancia PostgreSQL local", pero `environment.json` registra `target = SUPABASE pocg-pruebas`. La palabra "local" es texto fijo de la plantilla, no el destino de la prueba.
- **Lo que esto NO es:** no es una aprobación de PoC-G. Es una sola pasada de dos, y la mezcla no se pudo evaluar de forma confiable en la instancia gratuita. Según la decisión del 29-dic, la pasada 2 no se lanza. S2 completa (2 pasadas, mezcla incluida) se repite en el proyecto Pro antes de la primera escuela.
