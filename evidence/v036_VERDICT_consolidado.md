# Veredicto PoC-G v0.3.6 (consolidado por mecanismo)

_PostgreSQL 16.15 **local**. No es una validacion de Supabase. Generado por `tools/v036_report.py` a partir de `results/v036/*/verdict.json`; cada pasada tiene su propio `VERDICT.md` con el detalle y la procedencia de cada etapa._

Regla: un criterio es APROBADO (local) solo si lo aprueban las **dos** pasadas (semillas 1001 y 2002); basta un rechazo para RECHAZADO; cualquier pasada inconclusa, no ejecutada o ausente da INCONCLUSO.

## Mecanismo `advisory`

| Criterio | Pasada 1 | Pasada 2 | **Consolidado** |
|---|---|---|---|
| C9-1 invariantes V1-V4,V6 y V5 (CON-36..40, ambos ordenes y carrera libre) | APROBADO (local) | APROBADO (local) | **APROBADO (local)** |
| C9-2 bloqueo esperado observado en el 100% de deterministas | APROBADO (local) | APROBADO (local) | **APROBADO (local)** |
| C9-3 0 interbloqueos (40P01) en todas las ejecuciones normales | APROBADO (local) | APROBADO (local) | **APROBADO (local)** |
| C9-4 0 errores 55P03 en deterministas | APROBADO (local) | APROBADO (local) | **APROBADO (local)** |
| C9-5 resultado de cada orden coincide con la tabla de C.6 (D-1 y D-3 aprobadas; D-2 y D-4 declaradas) | APROBADO (local) | APROBADO (local) | **APROBADO (local)** |
| C9-6 INT-19: detecta las 5 corrupciones y 0 hallazgos con datos validos | APROBADO (local) | APROBADO (local) | **APROBADO (local)** |
| C9-7 inanicion de E8a y C3: >=99,9% < T_max y ninguno sin completar en 60 s | APROBADO (local) | APROBADO (local) | **APROBADO (local)** |
| Mezcla de operaciones (C.10): 2 ejecuciones | APROBADO (local) | APROBADO (local) | **APROBADO (local)** |
| V-ADV-1 cobertura del protocolo (matriz, auditoria pg_locks, omisiones, guardia de escritura) | APROBADO (local) | APROBADO (local) | **APROBADO (local)** |
| V-ADV-2 bloqueos transaccionales (COMMIT, ROLLBACK, error, excepcion, cancelacion, terminacion) | APROBADO (local) | APROBADO (local) | **APROBADO (local)** |
| V-ADV-3 colisiones de clave (sin perdida de exclusion, sin corrupcion, sin interbloqueo) | APROBADO (local) | APROBADO (local) | **APROBADO (local)** |
| V-K1 E8a NOT_FOUND bloquea por parametro (K1-NF A/B, carrera, mutacion) | APROBADO (local) | APROBADO (local) | **APROBADO (local)** |
| V-K2 alta/reactivacion de membresias (K2-1, K2-1b, K2-2 A/B, carrera, mutaciones) | APROBADO (local) | APROBADO (local) | **APROBADO (local)** |
| V-T instante efectivo (T-P2-1, T-P2-2, T-P2-3, T-C6-1, T-F1-1) | APROBADO (local) | APROBADO (local) | **APROBADO (local)** |
| V-A1 aislamiento de la mezcla (regresion int19 -> mix, control negativo, CLI con race reutilizada) | APROBADO (local) | APROBADO (local) | **APROBADO (local)** |

| Validez del arnes | Pasada 1 | Pasada 2 |
|---|---|---|
| C1_comportamientos | OK | OK |
| deadlock_deliberado_40P01 | OK | OK |
| mutacion_E8a_sin_R3 | OK | OK |
| mutacion_E8a_sin_R4 | OK | OK |

**Consolidado `advisory`:** TODOS LOS CRITERIOS APROBADOS EN POSTGRESQL LOCAL (2 pasadas). No valida Supabase.

### Inanicion (C9-7) con `advisory`

| Pasada | Celda | Estado | Intentos | % < T_max | p50 s | p99 s | max s | F1 sonda p50 / p99 / max s (n) | F1 carga turnos/s | Esperas muestreadas (Lock) |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | STARV-E8a W=8 | PASS | 1000/1000 | 100.00 | 0.014 | 0.023 | 0.03 | 0.019 / 0.028 / 0.028 (65) | 611 | {"Lock:advisory": 857} |
| 1 | STARV-C3 W=8 | PASS | 1000/1000 | 100.00 | 0.013 | 0.022 | 0.04 | 0.023 / 0.040 / 0.041 (121) | 862 | {"Lock:advisory": 306, "Lock:transactionid": 42} |
| 1 | STARV-E8a W=32 | PASS | 1000/1000 | 100.00 | 0.050 | 0.071 | 0.08 | 0.063 / 0.097 / 0.098 (192) | 655 | {"Lock:advisory": 12449} |
| 1 | STARV-C3 W=32 | PASS | 1000/1000 | 100.00 | 0.041 | 0.078 | 0.10 | 0.054 / 0.120 / 0.139 (310) | 800 | {"Lock:transactionid": 708, "Lock:advisory": 4103} |
| 1 | STARV-E8a W=128 | PASS | 1000/1000 | 100.00 | 0.219 | 0.318 | 0.36 | 0.240 / 0.410 / 0.507 (513) | 578 | {"Lock:advisory": 218649} |
| 1 | STARV-C3 W=128 | PASS | 1000/1000 | 100.00 | 0.109 | 0.228 | 0.35 | 0.093 / 0.308 / 0.392 (657) | 750 | {"Lock:transactionid": 6479, "Lock:advisory": 36804} |
| 2 | STARV-E8a W=8 | PASS | 1000/1000 | 100.00 | 0.009 | 0.014 | 0.02 | 0.015 / 0.024 / 0.024 (45) | 866 | {"Lock:advisory": 594} |
| 2 | STARV-C3 W=8 | PASS | 1000/1000 | 100.00 | 0.010 | 0.016 | 0.02 | 0.018 / 0.030 / 0.036 (105) | 994 | {"Lock:advisory": 315, "Lock:transactionid": 47} |
| 2 | STARV-E8a W=32 | PASS | 1000/1000 | 100.00 | 0.034 | 0.045 | 0.05 | 0.041 / 0.070 / 0.071 (139) | 972 | {"Lock:advisory": 8240} |
| 2 | STARV-C3 W=32 | PASS | 1000/1000 | 100.00 | 0.025 | 0.040 | 0.05 | 0.038 / 0.065 / 0.071 (222) | 1337 | {"Lock:transactionid": 415, "Lock:advisory": 2360} |
| 2 | STARV-E8a W=128 | PASS | 1000/1000 | 100.00 | 0.136 | 0.177 | 0.20 | 0.146 / 0.240 / 0.279 (408) | 936 | {"Lock:advisory": 130530} |
| 2 | STARV-C3 W=128 | PASS | 1000/1000 | 100.00 | 0.073 | 0.142 | 0.18 | 0.074 / 0.201 / 0.316 (478) | 1144 | {"Lock:transactionid": 4440, "Lock:advisory": 25877, "Lock:extend": 1} |

### Coste (sin umbral [PENDIENTE]) con `advisory`

| Pasada | E8a n=1 p50 s | n=10 | n=50 | n=200 | F1 sin E8a p50 / p99 s | F1 con E8a concurrente p50 / p99 s |
|---|---|---|---|---|---|---|
| 1 | 0.0047 | 0.0087 | 0.0269 | 0.1621 | 0.0046 / 0.0078 | 0.0096 / 0.0138 |
| 2 | 0.0035 | 0.0054 | 0.0175 | 0.1074 | 0.0029 / 0.0042 | 0.0069 / 0.0084 |

### Mezcla 2 x 30 min con `advisory`

| Pasada | Ejecucion | Semilla | Estado | Operaciones | V1..V7 | J-expire (turnos / pasadas) | A-2: pendientes con expires_at <= t_ref (FALLA si >0) | A-2: vencidos tras t_ref (registro) | Precondicion A-1 | SQLSTATE |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 0 | 1001 | PASS | 812345 | {'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0} | 37684 / 356 | 0 | 1 | filas={'organizations': 0, 'profiles': 0, 'memberships': 0, 'classes': 0, 'assignments': 0, 'class_enrollments': 0, 'class_join_codes': 0, 'invitations': 0, 'conversations': 0, 'help_turns': 0} V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0} | {} |
| 1 | 1 | 1002 | PASS | 817684 | {'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0} | 37705 / 356 | 0 | 0 | filas={'organizations': 0, 'profiles': 0, 'memberships': 0, 'classes': 0, 'assignments': 0, 'class_enrollments': 0, 'class_join_codes': 0, 'invitations': 0, 'conversations': 0, 'help_turns': 0} V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0} | {} |
| 2 | 0 | 2002 | PASS | 1295906 | {'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0} | 59994 / 355 | 0 | 1 | filas={'organizations': 0, 'profiles': 0, 'memberships': 0, 'classes': 0, 'assignments': 0, 'class_enrollments': 0, 'class_join_codes': 0, 'invitations': 0, 'conversations': 0, 'help_turns': 0} V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0} | {} |
| 2 | 1 | 2003 | PASS | 1325189 | {'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0} | 60637 / 355 | 0 | 5 | filas={'organizations': 0, 'profiles': 0, 'memberships': 0, 'classes': 0, 'assignments': 0, 'class_enrollments': 0, 'class_join_codes': 0, 'invitations': 0, 'conversations': 0, 'help_turns': 0} V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0} | {} |

## Global PoC-G

PoC-G **no esta aprobada** mientras algun criterio obligatorio siga RECHAZADO o INCONCLUSO para el mecanismo que se adopte. Un mecanismo con todos los criterios aprobados en local pasaria a la siguiente fase de validacion (Supabase, funciones reales); eso no equivale a aprobar PoC-G en Supabase.

