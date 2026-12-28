# Veredicto PoC-G (perfil `full`, mecanismo `advisory`)

**Global:** INCONCLUSA: faltan las pruebas de validez del arnes

_Instancia PostgreSQL 16.15 local; no es una validacion de Supabase._

## Procedencia de las etapas

| Etapa | Commit del arnes | Semilla | Conservada de |
|---|---|---|---|
| int19 | 3642b218bc | 1001 | — (ejecutada aqui) |
| a1reg | 3642b218bc | 1001 | — (ejecutada aqui) |
| race | 3642b218bc | 1001 | — (ejecutada aqui) |
| mix | 3642b218bc | 1001 | — (ejecutada aqui) |

Commit probado: `3642b218bcc31f3b4896ace062659dc53393de8d`

## Validez del arnes

- C1_comportamientos: **NO EJECUTADO**
- deadlock_deliberado_40P01: **NO EJECUTADO**
- mutaciones: **NO EJECUTADO**

## Criterios (C.9 sin cambios; V-ADV, V-K, V-R, V-P, V-I, V-T y V-A1 adicionales)

| Criterio | Estado | Detalle |
|---|---|---|
| C9-1 invariantes V1-V4,V6 y V5 (CON-36..40, ambos ordenes y carrera libre) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | iteraciones con violacion=0 |
| C9-2 bloqueo esperado observado en el 100% de deterministas | **NO EJECUTADO** | observado 0/0 |
| C9-3 0 interbloqueos (40P01) en todas las ejecuciones normales | **INCONCLUSO** | 40P01 por SQLSTATE=0; 'deadlock detected' en log del servidor (ventanas de etapas normales)=0; FALTAN: deterministas incompletas o no ejecutadas; inanicion no ejecutada |
| C9-4 0 errores 55P03 en deterministas | **NO EJECUTADO** | 55P03=0 |
| C9-5 resultado de cada orden coincide con la tabla de C.6 (D-1 y D-3 aprobadas; D-2 y D-4 declaradas) | **NO EJECUTADO** | discrepancias=0 |
| C9-6 INT-19: detecta las 5 corrupciones y 0 hallazgos con datos validos | **APROBADO (local)** | {"INT-19-corruption-a": "PASS", "INT-19-corruption-b": "PASS", "INT-19-corruption-c": "PASS", "INT-19-corruption-d": "PASS", "INT-19-corruption-e": "PASS"} |
| C9-7 inanicion de E8a y C3: >=99,9% < T_max y ninguno sin completar en 60 s | **NO EJECUTADO** |  |
| Mezcla de operaciones (C.10): 2 ejecuciones | **RECHAZADO** | run0: operaciones de aplicacion=226825 (omitidas SKIP=23078) V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0, 'V8': 0, 'V9': 0, 'V12': 0, 'V10': 0, 'V11': 0, 'V13': 0, 'V14': 0} J-expire: 281 ejecuciones del job, 4563 turnos expirados; A-2 pendientes<=t_ref=0 vencidos tras t_ref=16; precondicion A-1 filas=0 V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0, 'V8': 0, 'V9': 0, 'V12': 0, 'V10': 0, 'V11': 0, 'V13': 0, 'V14': 0}; run1: operaciones de aplicacion=180244 (omitidas SKIP=18567) V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0, 'V8': 0, 'V9': 0, 'V12': 0, 'V10': 0, 'V11': 0, 'V13': 0, 'V14': 0} J-expire: 269 ejecuciones del job, 3665 turnos expirados; A-2 pendientes<=t_ref=0 vencidos tras t_ref=0; precondicion A-1 filas=0 V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0, 'V8': 0, 'V9': 0, 'V12': 0, 'V10': 0, 'V11': 0, 'V13': 0, 'V14': 0} |
| V-ADV-1 cobertura del protocolo (matriz, auditoria pg_locks, omisiones, guardia de escritura) | **NO EJECUTADO** |  |
| V-ADV-2 bloqueos transaccionales (COMMIT, ROLLBACK, error, excepcion, cancelacion, terminacion) | **NO EJECUTADO** |  |
| V-ADV-3 colisiones de clave (sin perdida de exclusion, sin corrupcion, sin interbloqueo) | **NO EJECUTADO** |  |
| V-K1 E8a NOT_FOUND bloquea por parametro (K1-NF A/B, carrera, mutacion) | **NO EJECUTADO** |  |
| V-K2 alta/reactivacion de membresias (K2-1, K2-1b, K2-2 A/B, carrera, mutaciones) | **NO EJECUTADO** |  |
| V-R reinscripcion y relaciones bajo concurrencia (UNENROLL vs C6/C7/B3/B7, dos reinscripciones, E8a vs reactivacion, ids de otra organizacion) | **NO EJECUTADO** |  |
| V-P R2 de M1 frente a la escritura del perfil (B7 vs M1, ordenes A/B, carrera, mutacion sin R2) | **NO EJECUTADO** |  |
| V-38 escenarios concurrentes de v0.3.8 (revocacion, organizacion, ...; ordenes A/B, carrera, mutaciones) | **NO EJECUTADO** |  |
| V-I reinscripcion, idempotencia, relaciones multi-tenant y TURN_END (casos secuenciales) | **NO EJECUTADO** |  |
| V-T instante efectivo (T-P2-1, T-P2-2, T-P2-3, T-C6-1, T-F1-1, T-INV-1) | **NO EJECUTADO** |  |
| V-A1 aislamiento de la mezcla (regresion int19 -> mix, control negativo, CLI con race reutilizada) | **APROBADO (local)** | {"A1-R1 int19 -> mix": "PASS", "A1-R2 corrupciones dejadas -> stage_mix trunca": "PASS", "A1-R3 control negativo sin truncar -> INVALID_HARNESS": "PASS", "A1-R4 CLI int19 mix con race reutilizada (mismo commit)": "PASS"} |
| V-V13 auditoria de V13 al comienzo y al final de cada etapa (DR7-1) | **APROBADO (local)** | 4 etapas auditadas; con V13 rota: ninguna |
