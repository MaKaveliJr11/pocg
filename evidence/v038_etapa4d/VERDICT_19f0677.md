# Veredicto PoC-G (perfil `smoke`, mecanismo `advisory`)

**Global:** SIN VEREDICTO: perfil smoke (repeticiones insuficientes); no constituye aprobacion

_Instancia PostgreSQL 16.15 local; no es una validacion de Supabase._

## Procedencia de las etapas

| Etapa | Commit del arnes | Semilla | Conservada de |
|---|---|---|---|
| behaviors | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| coverage | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| deadlock | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| mutations | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| deterministic | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| kscen | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| rscen | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| pscen | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| vscen | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| integrity | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| temporal | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| int19 | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| a1reg | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| race | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| mix | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| starvation | 19f0677fb9 | 1001 | — (ejecutada aqui) |
| cost | 19f0677fb9 | 1001 | — (ejecutada aqui) |

Commit probado: `19f0677fb9b33fdda3613921f7048eef0df0713b`

## Validez del arnes

- C1_comportamientos: **OK**
- deadlock_deliberado_40P01: **OK**
- mutacion_E8a_sin_R3: **OK**
- mutacion_E8a_sin_R4: **OK**

## Criterios (C.9 sin cambios; V-ADV, V-K, V-R, V-P, V-I, V-T y V-A1 adicionales)

| Criterio | Estado | Detalle |
|---|---|---|
| C9-1 invariantes V1-V4,V6 y V5 (CON-36..40, ambos ordenes y carrera libre) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | iteraciones con violacion=0 |
| C9-2 bloqueo esperado observado en el 100% de deterministas | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | observado 220/220 |
| C9-3 0 interbloqueos (40P01) en todas las ejecuciones normales | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | 40P01 por SQLSTATE=0; 'deadlock detected' en log del servidor (ventanas de etapas normales)=0; FALTAN: deterministas incompletas o no ejecutadas; carrera libre incompleta o no ejecutada; mezcla 2 x 30 min no ejecutada; STARV-E8a W=8: 20/20 intentos ejecutados; STARV-C3 W=8: 20/20 intentos ejecutados; STARV-E8a W=32: 20/20 intentos ejecutados; STARV-C3 W=32: 20/20 intentos ejecutados; STARV-E8a W=128: 20/20 intentos ejecutados; STARV-C3 W=128: 20/20 intentos ejecutados |
| C9-4 0 errores 55P03 en deterministas | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | 55P03=0 |
| C9-5 resultado de cada orden coincide con la tabla de C.6 (D-1 y D-3 aprobadas; D-2 y D-4 declaradas) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | discrepancias=0 |
| C9-6 INT-19: detecta las 5 corrupciones y 0 hallazgos con datos validos | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | {"INT-19-corruption-a": "PASS", "INT-19-corruption-b": "PASS", "INT-19-corruption-c": "PASS", "INT-19-corruption-d": "PASS", "INT-19-corruption-e": "PASS"} |
| C9-7 inanicion de E8a y C3: >=99,9% < T_max y ninguno sin completar en 60 s | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | STARV-E8a W=8: 20/20 intentos, bajo T_max=100.00%, max=0.02s; STARV-C3 W=8: 20/20 intentos, bajo T_max=100.00%, max=0.02s; STARV-E8a W=32: 20/20 intentos, bajo T_max=100.00%, max=0.06s; STARV-C3 W=32: 20/20 intentos, bajo T_max=100.00%, max=0.05s; STARV-E8a W=128: 20/20 intentos, bajo T_max=100.00%, max=0.23s; STARV-C3 W=128: 20/20 intentos, bajo T_max=100.00%, max=0.19s |
| Mezcla de operaciones (C.10): 2 ejecuciones | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | run0: operaciones de aplicacion=8905 (omitidas SKIP=124) V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0, 'V8': 0, 'V9': 0, 'V12': 0, 'V10': 0, 'V11': 0, 'V13': 0, 'V14': 0} J-expire: 4 ejecuciones del job, 0 turnos expirados; A-2 pendientes<=t_ref=0 vencidos tras t_ref=0; precondicion A-1 filas=0 V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0, 'V8': 0, 'V9': 0, 'V12': 0, 'V10': 0, 'V11': 0, 'V13': 0, 'V14': 0}; run1: operaciones de aplicacion=9734 (omitidas SKIP=136) V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0, 'V8': 0, 'V9': 0, 'V12': 0, 'V10': 0, 'V11': 0, 'V13': 0, 'V14': 0} J-expire: 4 ejecuciones del job, 0 turnos expirados; A-2 pendientes<=t_ref=0 vencidos tras t_ref=0; precondicion A-1 filas=0 V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0, 'V8': 0, 'V9': 0, 'V12': 0, 'V10': 0, 'V11': 0, 'V13': 0, 'V14': 0} |
| V-ADV-1 cobertura del protocolo (matriz, auditoria pg_locks, omisiones, guardia de escritura) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | auditoria completa 29/29; omisiones detectadas 108/108; guardia 80/80 esperadas |
| V-ADV-2 bloqueos transaccionales (COMMIT, ROLLBACK, error, excepcion, cancelacion, terminacion) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | 9/9; un bloqueo tomado dentro de una subtransaccion que se deshace (SAVEPOINT/EXCEPTION) SE LIBERA: las funciones reales deben tomar los bloqueos fuera de bloques EXCEPTION |
| V-ADV-3 colisiones de clave (sin perdida de exclusion, sin corrupcion, sin interbloqueo) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | escenarios {'CON-39-col': {'A': {'PASS': 5, 'FAIL': 0, 'INCONCLUSIVE': 0}, 'B': {'PASS': 5, 'FAIL': 0, 'INCONCLUSIVE': 0}, 'race': {'PASS': 20, 'FAIL': 0, 'INCONCLUSIVE': 0}}, 'CON-37a-col': {'A': {'PASS': 5, 'FAIL': 0, 'INCONCLUSIVE': 0}, 'B': {'PASS': 5, 'FAIL': 0, 'INCONCLUSIVE': 0}, 'race': {'PASS': 20, 'FAIL': 0, 'INCONCLUSIVE': 0}}}; COL-4 {'reps': 20, 'deadlocks': 0} |
| V-K1 E8a NOT_FOUND bloquea por parametro (K1-NF A/B, carrera, mutacion) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | celdas={'K1-NF/A': (10, 10), 'K1-NF/B': (10, 10), 'K1-NF/race': (100, 100)}; mutaciones detectadas={'MUT-K1_byid_por_lectura': True} |
| V-K2 alta/reactivacion de membresias (K2-1, K2-1b, K2-2 A/B, carrera, mutaciones) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | celdas={'K2-1/A': (10, 10), 'K2-1/B': (10, 10), 'K2-1b/A': (10, 10), 'K2-1b/B': (10, 10), 'K2-2/A': (10, 10), 'K2-2/B': (10, 10), 'K2-1/race': (100, 100), 'K2-1b/race': (100, 100), 'K2-2/race': (100, 100)}; mutaciones detectadas={'MUT-K2_sin_ranura': True, 'MUT-K2_reactiva_anonimizada': True} |
| V-R reinscripcion y relaciones bajo concurrencia (UNENROLL vs C6/C7/B3/B7, dos reinscripciones, E8a vs reactivacion, ids de otra organizacion) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | celdas={'R-UN-C7/A': (10, 10), 'R-UN-C7/B': (10, 10), 'R-UN-C6/A': (10, 10), 'R-UN-C6/B': (10, 10), 'R-UN-B3/A': (10, 10), 'R-UN-B3/B': (10, 10), 'R-UN-B7/A': (10, 10), 'R-UN-B7/B': (10, 10), 'R-RE-C7C7/A': (10, 10), 'R-RE-C7C7/B': (10, 10), 'R-RE-C6B3/A': (10, 10), 'R-RE-C6B3/B': (10, 10), 'R-E8a-C7/A': (10, 10), 'R-E8a-C7/B': (10, 10), 'R-E8a-C6/A': (10, 10), 'R-E8a-C6/B': (10, 10), 'R-E8a-B3/A': (10, 10), 'R-E8a-B3/B': (10, 10), 'R-E8a-M1/A': (10, 10), 'R-E8a-M1/B': (10, 10), 'R-X-ORG/A': (10, 10), 'R-X-ORG/B': (10, 10), 'R-UN-C7/race': (100, 100), 'R-UN-C6/race': (100, 100), 'R-UN-B3/race': (100, 100), 'R-UN-B7/race': (100, 100), 'R-RE-C7C7/race': (100, 100), 'R-RE-C6B3/race': (100, 100), 'R-CR-C7C7/race': (100, 100), 'R-E8a-C7/race': (100, 100), 'R-E8a-C6/race': (100, 100), 'R-E8a-B3/race': (100, 100), 'R-E8a-M1/race': (100, 100), 'R-X-ORG/race': (100, 100)}; mutaciones detectadas={'MUT-R1_conflicto_como_inscrito': True, 'MUT-R2_sin_R7': True} |
| V-P R2 de M1 frente a la escritura del perfil (B7 vs M1, ordenes A/B, carrera, mutacion sin R2) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | celdas={'P-B7-M1s/A': (10, 10), 'P-B7-M1s/B': (10, 10), 'P-B7-M1a/A': (10, 10), 'P-B7-M1a/B': (10, 10), 'R-C8-B7/A': (10, 10), 'R-C8-B7/B': (10, 10), 'P-B7-M1s/race': (100, 100), 'P-B7-M1a/race': (100, 100), 'R-C8-B7/race': (100, 100)}; mutaciones detectadas={'MUT-P1_M1_sin_R2': True, 'MUT-C8-R2': True, 'MUT-V13-C8P': True} |
| V-38 escenarios concurrentes de v0.3.8 (revocacion, organizacion, ...; ordenes A/B, carrera, mutaciones) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | celdas={'T-REV-B7/A': (10, 10), 'T-REV-B7/B': (10, 10), 'T-REV-B3/A': (10, 10), 'T-REV-B3/B': (10, 10), 'T-ORG-B7/A': (10, 10), 'T-ORG-B7/B': (10, 10), 'T-USE-1/A': (10, 10), 'T-USE-1/B': (10, 10), 'T-USE-2/A': (10, 10), 'T-USE-2/B': (10, 10), 'T-USE-3/A': (10, 10), 'T-USE-3/B': (10, 10), 'T-REV-C6/A': (10, 10), 'T-REV-C6/B': (10, 10), 'T-MODE-4/A': (10, 10), 'T-MODE-4/B': (10, 10), 'T-ORG-C6/A': (10, 10), 'T-ORG-C6/B': (10, 10), 'R-C6-AUTO-C8/A': (10, 10), 'R-C6-AUTO-C8/B': (10, 10), 'R-C6-C8/A': (10, 10), 'R-C6-C8/B': (10, 10), 'R-C6-M1/A': (10, 10), 'R-C6-M1/B': (10, 10), 'T-ACT-C6/A': (10, 10), 'T-ACT-C6/B': (10, 10), 'P-B7-C6/A': (10, 10), 'P-B7-C6/B': (10, 10), 'T-ACT-B3/A': (10, 10), 'T-ACT-B3/B': (10, 10), 'T-CAP-1/A': (10, 10), 'T-CAP-1/B': (10, 10), 'T-CAP-2/A': (10, 10), 'T-CAP-2/B': (10, 10), 'T-CAP-3/A': (10, 10), 'T-CAP-3/B': (10, 10), 'T-CAP-4/A': (10, 10), 'T-CAP-4/B': (10, 10), 'T-PACK-1/A': (10, 10), 'T-PACK-1/B': (10, 10), 'T-PACK-2/A': (10, 10), 'T-PACK-2/B': (10, 10), 'CON-38p/A': (10, 10), 'CON-38p/B': (10, 10), 'CON-38q/A': (10, 10), 'CON-38q/B': (10, 10), 'T-C4-ARCH/A': (10, 10), 'T-C4-ARCH/B': (10, 10), 'T-C3-ARCH/A': (10, 10), 'T-C3-ARCH/B': (10, 10), 'T-REV-B7/race': (100, 100), 'T-REV-B3/race': (100, 100), 'T-ORG-B7/race': (100, 100), 'T-USE-1/race': (100, 100), 'T-USE-2/race': (100, 100), 'T-USE-3/race': (100, 100), 'T-REV-C6/race': (100, 100), 'T-MODE-4/race': (100, 100), 'T-ORG-C6/race': (100, 100), 'R-C6-AUTO-C8/race': (100, 100), 'R-C6-C8/race': (100, 100), 'R-C6-M1/race': (100, 100), 'T-ACT-C6/race': (100, 100), 'P-B7-C6/race': (100, 100), 'T-ACT-B3/race': (100, 100), 'T-CAP-1/race': (100, 100), 'T-CAP-2/race': (100, 100), 'T-CAP-3/race': (100, 100), 'T-CAP-4/race': (100, 100), 'T-PACK-1/race': (100, 100), 'T-PACK-2/race': (100, 100), 'CON-38p/race': (100, 100), 'CON-38q/race': (100, 100), 'T-C4-ARCH/race': (100, 100), 'T-C3-ARCH/race': (100, 100)}; mutaciones detectadas={'MUT-REV-B7-R6': True, 'MUT-REV-B3-R6': True, 'MUT-ORG-B7': True, 'MUT-USE': True, 'MUT-MODE': True, 'MUT-C6-R3': True, 'MUT-C6-SLOT': True, 'MUT-C6-R2': True, 'MUT-B3-R3': True, 'MUT-38P-R3': True, 'MUT-38Q-R4': True, 'MUT-H26-R4': True, 'MUT-CAP-R4K': True} |
| V-I reinscripcion, idempotencia, relaciones multi-tenant y TURN_END (casos secuenciales) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | 339 casos x 10; todos PASS |
| V-T instante efectivo (T-P2-1, T-P2-2, T-P2-3, T-C6-1, T-F1-1, T-INV-1) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | T-P2-1 turno vence durante la espera: 10/10; T-P2-2 turno vigente al comprobar: 10/10; T-P2-3 frontera expires_at = t: 10/10; T-C6-1 codigo vence durante la espera: 10/10; T-F1-1 la espera de F1 no consume vigencia: 10/10; T-INV-1 invitacion vence durante la espera: 10/10 |
| V-A1 aislamiento de la mezcla (regresion int19 -> mix, control negativo, CLI con race reutilizada) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | {"A1-R1 int19 -> mix": "PASS", "A1-R2 corrupciones dejadas -> stage_mix trunca": "PASS", "A1-R3 control negativo sin truncar -> INVALID_HARNESS": "PASS", "A1-R4 CLI int19 mix con race reutilizada (mismo commit)": "PASS"} |
| V-V13 auditoria de V13 al comienzo y al final de cada etapa (DR7-1) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | 17 etapas auditadas; con V13 rota: ninguna |
