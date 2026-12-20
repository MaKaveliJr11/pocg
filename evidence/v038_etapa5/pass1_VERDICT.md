# Veredicto PoC-G (perfil `full`, mecanismo `advisory`)

**Global:** APROBADA en PostgreSQL LOCAL con esta pasada (requiere las 2 pasadas con semillas distintas; NO valida Supabase)

_Instancia PostgreSQL 16.15 local; no es una validacion de Supabase._

## Procedencia de las etapas

| Etapa | Commit del arnes | Semilla | Conservada de |
|---|---|---|---|
| behaviors | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| coverage | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| deadlock | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| mutations | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| deterministic | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| kscen | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| rscen | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| pscen | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| vscen | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| integrity | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| temporal | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| int19 | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| a1reg | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| race | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| mix | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| starvation | 5d7dd30eec | 1001 | — (ejecutada aqui) |
| cost | 5d7dd30eec | 1001 | — (ejecutada aqui) |

Commit probado: `5d7dd30eec18138ab16139ef2422b32d3e384d9f`

## Validez del arnes

- C1_comportamientos: **OK**
- deadlock_deliberado_40P01: **OK**
- mutacion_E8a_sin_R3: **OK**
- mutacion_E8a_sin_R4: **OK**

## Criterios (C.9 sin cambios; V-ADV, V-K, V-R, V-P, V-I, V-T y V-A1 adicionales)

| Criterio | Estado | Detalle |
|---|---|---|
| C9-1 invariantes V1-V4,V6 y V5 (CON-36..40, ambos ordenes y carrera libre) | **APROBADO (local)** | iteraciones con violacion=0 |
| C9-2 bloqueo esperado observado en el 100% de deterministas | **APROBADO (local)** | observado 4400/4400 |
| C9-3 0 interbloqueos (40P01) en todas las ejecuciones normales | **APROBADO (local)** | 40P01 por SQLSTATE=0; 'deadlock detected' en log del servidor (ventanas de etapas normales)=0 |
| C9-4 0 errores 55P03 en deterministas | **APROBADO (local)** | 55P03=0 |
| C9-5 resultado de cada orden coincide con la tabla de C.6 (D-1 y D-3 aprobadas; D-2 y D-4 declaradas) | **APROBADO (local)** | discrepancias=0 |
| C9-6 INT-19: detecta las 5 corrupciones y 0 hallazgos con datos validos | **APROBADO (local)** | {"INT-19-corruption-a": "PASS", "INT-19-corruption-b": "PASS", "INT-19-corruption-c": "PASS", "INT-19-corruption-d": "PASS", "INT-19-corruption-e": "PASS"} |
| C9-7 inanicion de E8a y C3: >=99,9% < T_max y ninguno sin completar en 60 s | **APROBADO (local)** | STARV-E8a W=8: 1000/1000 intentos, bajo T_max=100.00%, max=0.02s; STARV-C3 W=8: 1000/1000 intentos, bajo T_max=100.00%, max=0.02s; STARV-E8a W=32: 1000/1000 intentos, bajo T_max=100.00%, max=0.05s; STARV-C3 W=32: 1000/1000 intentos, bajo T_max=100.00%, max=0.09s; STARV-E8a W=128: 1000/1000 intentos, bajo T_max=100.00%, max=0.19s; STARV-C3 W=128: 1000/1000 intentos, bajo T_max=100.00%, max=0.15s |
| Mezcla de operaciones (C.10): 2 ejecuciones | **APROBADO (local)** | run0: operaciones de aplicacion=790115 (omitidas SKIP=87723) V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0, 'V8': 0, 'V9': 0, 'V12': 0, 'V10': 0, 'V11': 0, 'V13': 0, 'V14': 0} J-expire: 358 ejecuciones del job, 7822 turnos expirados; A-2 pendientes<=t_ref=0 vencidos tras t_ref=0; precondicion A-1 filas=0 V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0, 'V8': 0, 'V9': 0, 'V12': 0, 'V10': 0, 'V11': 0, 'V13': 0, 'V14': 0}; run1: operaciones de aplicacion=839237 (omitidas SKIP=93092) V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0, 'V8': 0, 'V9': 0, 'V12': 0, 'V10': 0, 'V11': 0, 'V13': 0, 'V14': 0} J-expire: 358 ejecuciones del job, 8655 turnos expirados; A-2 pendientes<=t_ref=0 vencidos tras t_ref=0; precondicion A-1 filas=0 V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0, 'V7': 0, 'V8': 0, 'V9': 0, 'V12': 0, 'V10': 0, 'V11': 0, 'V13': 0, 'V14': 0} |
| V-ADV-1 cobertura del protocolo (matriz, auditoria pg_locks, omisiones, guardia de escritura) | **APROBADO (local)** | auditoria completa 87/87; omisiones detectadas 324/324; guardia 240/240 esperadas |
| V-ADV-2 bloqueos transaccionales (COMMIT, ROLLBACK, error, excepcion, cancelacion, terminacion) | **APROBADO (local)** | 9/9; un bloqueo tomado dentro de una subtransaccion que se deshace (SAVEPOINT/EXCEPTION) SE LIBERA: las funciones reales deben tomar los bloqueos fuera de bloques EXCEPTION |
| V-ADV-3 colisiones de clave (sin perdida de exclusion, sin corrupcion, sin interbloqueo) | **APROBADO (local)** | escenarios {'CON-39-col': {'A': {'PASS': 200, 'FAIL': 0, 'INCONCLUSIVE': 0}, 'B': {'PASS': 200, 'FAIL': 0, 'INCONCLUSIVE': 0}, 'race': {'PASS': 1000, 'FAIL': 0, 'INCONCLUSIVE': 0}}, 'CON-37a-col': {'A': {'PASS': 200, 'FAIL': 0, 'INCONCLUSIVE': 0}, 'B': {'PASS': 200, 'FAIL': 0, 'INCONCLUSIVE': 0}, 'race': {'PASS': 1000, 'FAIL': 0, 'INCONCLUSIVE': 0}}}; COL-4 {'reps': 1000, 'deadlocks': 0} |
| V-K1 E8a NOT_FOUND bloquea por parametro (K1-NF A/B, carrera, mutacion) | **APROBADO (local)** | celdas={'K1-NF/A': (200, 200), 'K1-NF/B': (200, 200), 'K1-NF/race': (10000, 10000)}; mutaciones detectadas={'MUT-K1_byid_por_lectura': True} |
| V-K2 alta/reactivacion de membresias (K2-1, K2-1b, K2-2 A/B, carrera, mutaciones) | **APROBADO (local)** | celdas={'K2-1/A': (200, 200), 'K2-1/B': (200, 200), 'K2-1b/A': (200, 200), 'K2-1b/B': (200, 200), 'K2-2/A': (200, 200), 'K2-2/B': (200, 200), 'K2-1/race': (10000, 10000), 'K2-1b/race': (10000, 10000), 'K2-2/race': (10000, 10000)}; mutaciones detectadas={'MUT-K2_sin_ranura': True, 'MUT-K2_reactiva_anonimizada': True} |
| V-R reinscripcion y relaciones bajo concurrencia (UNENROLL vs C6/C7/B3/B7, dos reinscripciones, E8a vs reactivacion, ids de otra organizacion) | **APROBADO (local)** | celdas={'R-UN-C7/A': (200, 200), 'R-UN-C7/B': (200, 200), 'R-UN-C6/A': (200, 200), 'R-UN-C6/B': (200, 200), 'R-UN-B3/A': (200, 200), 'R-UN-B3/B': (200, 200), 'R-UN-B7/A': (200, 200), 'R-UN-B7/B': (200, 200), 'R-RE-C7C7/A': (200, 200), 'R-RE-C7C7/B': (200, 200), 'R-RE-C6B3/A': (200, 200), 'R-RE-C6B3/B': (200, 200), 'R-E8a-C7/A': (200, 200), 'R-E8a-C7/B': (200, 200), 'R-E8a-C6/A': (200, 200), 'R-E8a-C6/B': (200, 200), 'R-E8a-B3/A': (200, 200), 'R-E8a-B3/B': (200, 200), 'R-E8a-M1/A': (200, 200), 'R-E8a-M1/B': (200, 200), 'R-X-ORG/A': (200, 200), 'R-X-ORG/B': (200, 200), 'R-UN-C7/race': (10000, 10000), 'R-UN-C6/race': (10000, 10000), 'R-UN-B3/race': (10000, 10000), 'R-UN-B7/race': (10000, 10000), 'R-RE-C7C7/race': (10000, 10000), 'R-RE-C6B3/race': (10000, 10000), 'R-CR-C7C7/race': (10000, 10000), 'R-E8a-C7/race': (10000, 10000), 'R-E8a-C6/race': (10000, 10000), 'R-E8a-B3/race': (10000, 10000), 'R-E8a-M1/race': (10000, 10000), 'R-X-ORG/race': (10000, 10000)}; mutaciones detectadas={'MUT-R1_conflicto_como_inscrito': True, 'MUT-R2_sin_R7': True} |
| V-P R2 de M1 frente a la escritura del perfil (B7 vs M1, ordenes A/B, carrera, mutacion sin R2) | **APROBADO (local)** | celdas={'P-B7-M1s/A': (200, 200), 'P-B7-M1s/B': (200, 200), 'P-B7-M1a/A': (200, 200), 'P-B7-M1a/B': (200, 200), 'R-C8-B7/A': (200, 200), 'R-C8-B7/B': (200, 200), 'P-B7-M1s/race': (10000, 10000), 'P-B7-M1a/race': (10000, 10000), 'R-C8-B7/race': (10000, 10000)}; mutaciones detectadas={'MUT-P1_M1_sin_R2': True, 'MUT-C8-R2': True, 'MUT-V13-C8P': True} |
| V-38 escenarios concurrentes de v0.3.8 (revocacion, organizacion, ...; ordenes A/B, carrera, mutaciones) | **APROBADO (local)** | celdas={'T-REV-B7/A': (200, 200), 'T-REV-B7/B': (200, 200), 'T-REV-B3/A': (200, 200), 'T-REV-B3/B': (200, 200), 'T-ORG-B7/A': (200, 200), 'T-ORG-B7/B': (200, 200), 'T-USE-1/A': (200, 200), 'T-USE-1/B': (200, 200), 'T-USE-2/A': (200, 200), 'T-USE-2/B': (200, 200), 'T-USE-3/A': (200, 200), 'T-USE-3/B': (200, 200), 'T-REV-C6/A': (200, 200), 'T-REV-C6/B': (200, 200), 'T-MODE-4/A': (200, 200), 'T-MODE-4/B': (200, 200), 'T-ORG-C6/A': (200, 200), 'T-ORG-C6/B': (200, 200), 'R-C6-AUTO-C8/A': (200, 200), 'R-C6-AUTO-C8/B': (200, 200), 'R-C6-C8/A': (200, 200), 'R-C6-C8/B': (200, 200), 'R-C6-M1/A': (200, 200), 'R-C6-M1/B': (200, 200), 'T-ACT-C6/A': (200, 200), 'T-ACT-C6/B': (200, 200), 'P-B7-C6/A': (200, 200), 'P-B7-C6/B': (200, 200), 'T-ACT-B3/A': (200, 200), 'T-ACT-B3/B': (200, 200), 'T-CAP-1/A': (200, 200), 'T-CAP-1/B': (200, 200), 'T-CAP-2/A': (200, 200), 'T-CAP-2/B': (200, 200), 'T-CAP-3/A': (200, 200), 'T-CAP-3/B': (200, 200), 'T-CAP-4/A': (200, 200), 'T-CAP-4/B': (200, 200), 'T-PACK-1/A': (200, 200), 'T-PACK-1/B': (200, 200), 'T-PACK-2/A': (200, 200), 'T-PACK-2/B': (200, 200), 'CON-38p/A': (200, 200), 'CON-38p/B': (200, 200), 'CON-38q/A': (200, 200), 'CON-38q/B': (200, 200), 'T-C4-ARCH/A': (200, 200), 'T-C4-ARCH/B': (200, 200), 'T-C3-ARCH/A': (200, 200), 'T-C3-ARCH/B': (200, 200), 'T-REV-B7/race': (10000, 10000), 'T-REV-B3/race': (10000, 10000), 'T-ORG-B7/race': (10000, 10000), 'T-USE-1/race': (10000, 10000), 'T-USE-2/race': (10000, 10000), 'T-USE-3/race': (10000, 10000), 'T-REV-C6/race': (10000, 10000), 'T-MODE-4/race': (10000, 10000), 'T-ORG-C6/race': (10000, 10000), 'R-C6-AUTO-C8/race': (10000, 10000), 'R-C6-C8/race': (10000, 10000), 'R-C6-M1/race': (10000, 10000), 'T-ACT-C6/race': (10000, 10000), 'P-B7-C6/race': (10000, 10000), 'T-ACT-B3/race': (10000, 10000), 'T-CAP-1/race': (10000, 10000), 'T-CAP-2/race': (10000, 10000), 'T-CAP-3/race': (10000, 10000), 'T-CAP-4/race': (10000, 10000), 'T-PACK-1/race': (10000, 10000), 'T-PACK-2/race': (10000, 10000), 'CON-38p/race': (10000, 10000), 'CON-38q/race': (10000, 10000), 'T-C4-ARCH/race': (10000, 10000), 'T-C3-ARCH/race': (10000, 10000)}; mutaciones detectadas={'MUT-REV-B7-R6': True, 'MUT-REV-B3-R6': True, 'MUT-ORG-B7': True, 'MUT-USE': True, 'MUT-MODE': True, 'MUT-C6-R3': True, 'MUT-C6-SLOT': True, 'MUT-C6-R2': True, 'MUT-B3-R3': True, 'MUT-38P-R3': True, 'MUT-38Q-R4': True, 'MUT-H26-R4': True, 'MUT-CAP-R4K': True} |
| V-I reinscripcion, idempotencia, relaciones multi-tenant y TURN_END (casos secuenciales) | **APROBADO (local)** | 339 casos x 200; todos PASS |
| V-T instante efectivo (T-P2-1, T-P2-2, T-P2-3, T-C6-1, T-F1-1, T-INV-1) | **APROBADO (local)** | T-P2-1 turno vence durante la espera: 200/200; T-P2-2 turno vigente al comprobar: 200/200; T-P2-3 frontera expires_at = t: 200/200; T-C6-1 codigo vence durante la espera: 200/200; T-F1-1 la espera de F1 no consume vigencia: 200/200; T-INV-1 invitacion vence durante la espera: 200/200 |
| V-A1 aislamiento de la mezcla (regresion int19 -> mix, control negativo, CLI con race reutilizada) | **APROBADO (local)** | {"A1-R1 int19 -> mix": "PASS", "A1-R2 corrupciones dejadas -> stage_mix trunca": "PASS", "A1-R3 control negativo sin truncar -> INVALID_HARNESS": "PASS", "A1-R4 CLI int19 mix con race reutilizada (mismo commit)": "PASS"} |
| V-V13 auditoria de V13 al comienzo y al final de cada etapa (DR7-1) | **APROBADO (local)** | 17 etapas auditadas; con V13 rota: ninguna |
