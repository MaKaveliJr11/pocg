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
