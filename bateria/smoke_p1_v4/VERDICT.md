# Veredicto PoC-G (perfil `smoke`, mecanismo `advisory`)

**Global:** INCONCLUSA (hay criterios inconclusos o no ejecutados)

_Instancia PostgreSQL 16.15 local; no es una validacion de Supabase._

## Procedencia de las etapas

| Etapa | Commit del arnes | Semilla | Conservada de |
|---|---|---|---|
| behaviors | 6de1b3e45c | 1001 | — (ejecutada aqui) |
| coverage | 6de1b3e45c | 1001 | — (ejecutada aqui) |
| deadlock | 6de1b3e45c | 1001 | — (ejecutada aqui) |
| mutations | 6de1b3e45c | 1001 | — (ejecutada aqui) |
| deterministic | 6de1b3e45c | 1001 | — (ejecutada aqui) |
| kscen | 6de1b3e45c | 1001 | — (ejecutada aqui) |
| rscen | 6de1b3e45c | 1001 | — (ejecutada aqui) |
| pscen | 6de1b3e45c | 1001 | — (ejecutada aqui) |
| vscen | 6de1b3e45c | 1001 | — (ejecutada aqui) |
| integrity | 6de1b3e45c | 1001 | — (ejecutada aqui) |

Commit probado: `6de1b3e45c5c70036c49da667454e659b1fd1c01`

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
| C9-3 0 interbloqueos (40P01) en todas las ejecuciones normales | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | 40P01 por SQLSTATE=0; 'deadlock detected' en log del servidor (ventanas de etapas normales)=0; FALTAN: deterministas incompletas o no ejecutadas; carrera libre incompleta o no ejecutada; mezcla 2 x 30 min no ejecutada; inanicion no ejecutada |
| C9-4 0 errores 55P03 en deterministas | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | 55P03=0 |
| C9-5 resultado de cada orden coincide con la tabla de C.6 (D-1 y D-3 aprobadas; D-2 y D-4 declaradas) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | discrepancias=0 |
| C9-6 INT-19: detecta las 5 corrupciones y 0 hallazgos con datos validos | **NO EJECUTADO** |  |
| C9-7 inanicion de E8a y C3: >=99,9% < T_max y ninguno sin completar en 60 s | **NO EJECUTADO** |  |
| Mezcla de operaciones (C.10): 2 ejecuciones | **NO EJECUTADO** |  |
| V-ADV-1 cobertura del protocolo (matriz, auditoria pg_locks, omisiones, guardia de escritura) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | auditoria completa 29/29; omisiones detectadas 108/108; guardia 80/80 esperadas |
| V-ADV-2 bloqueos transaccionales (COMMIT, ROLLBACK, error, excepcion, cancelacion, terminacion) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | 9/9; un bloqueo tomado dentro de una subtransaccion que se deshace (SAVEPOINT/EXCEPTION) SE LIBERA: las funciones reales deben tomar los bloqueos fuera de bloques EXCEPTION |
| V-ADV-3 colisiones de clave (sin perdida de exclusion, sin corrupcion, sin interbloqueo) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | escenarios {'CON-39-col': {'A': {'PASS': 5, 'FAIL': 0, 'INCONCLUSIVE': 0}, 'B': {'PASS': 5, 'FAIL': 0, 'INCONCLUSIVE': 0}, 'race': {'PASS': 20, 'FAIL': 0, 'INCONCLUSIVE': 0}}, 'CON-37a-col': {'A': {'PASS': 5, 'FAIL': 0, 'INCONCLUSIVE': 0}, 'B': {'PASS': 5, 'FAIL': 0, 'INCONCLUSIVE': 0}, 'race': {'PASS': 20, 'FAIL': 0, 'INCONCLUSIVE': 0}}}; COL-4 {'reps': 20, 'deadlocks': 0} |
| V-K1 E8a NOT_FOUND bloquea por parametro (K1-NF A/B, carrera, mutacion) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | celdas={'K1-NF/A': (10, 10), 'K1-NF/B': (10, 10), 'K1-NF/race': (100, 100)}; mutaciones detectadas={'MUT-K1_byid_por_lectura': True} |
| V-K2 alta/reactivacion de membresias (K2-1, K2-1b, K2-2 A/B, carrera, mutaciones) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | celdas={'K2-1/A': (10, 10), 'K2-1/B': (10, 10), 'K2-1b/A': (10, 10), 'K2-1b/B': (10, 10), 'K2-2/A': (10, 10), 'K2-2/B': (10, 10), 'K2-1/race': (100, 100), 'K2-1b/race': (100, 100), 'K2-2/race': (100, 100)}; mutaciones detectadas={'MUT-K2_sin_ranura': True, 'MUT-K2_reactiva_anonimizada': True} |
| V-R reinscripcion y relaciones bajo concurrencia (UNENROLL vs C6/C7/B3/B7, dos reinscripciones, E8a vs reactivacion, ids de otra organizacion) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | celdas={'R-UN-C7/A': (10, 10), 'R-UN-C7/B': (10, 10), 'R-UN-C6/A': (10, 10), 'R-UN-C6/B': (10, 10), 'R-UN-B3/A': (10, 10), 'R-UN-B3/B': (10, 10), 'R-UN-B7/A': (10, 10), 'R-UN-B7/B': (10, 10), 'R-RE-C7C7/A': (10, 10), 'R-RE-C7C7/B': (10, 10), 'R-RE-C6B3/A': (10, 10), 'R-RE-C6B3/B': (10, 10), 'R-E8a-C7/A': (10, 10), 'R-E8a-C7/B': (10, 10), 'R-E8a-C6/A': (10, 10), 'R-E8a-C6/B': (10, 10), 'R-E8a-B3/A': (10, 10), 'R-E8a-B3/B': (10, 10), 'R-E8a-M1/A': (10, 10), 'R-E8a-M1/B': (10, 10), 'R-X-ORG/A': (10, 10), 'R-X-ORG/B': (10, 10), 'R-UN-C7/race': (100, 100), 'R-UN-C6/race': (100, 100), 'R-UN-B3/race': (100, 100), 'R-UN-B7/race': (100, 100), 'R-RE-C7C7/race': (100, 100), 'R-RE-C6B3/race': (100, 100), 'R-CR-C7C7/race': (100, 100), 'R-E8a-C7/race': (100, 100), 'R-E8a-C6/race': (100, 100), 'R-E8a-B3/race': (100, 100), 'R-E8a-M1/race': (100, 100), 'R-X-ORG/race': (100, 100)}; mutaciones detectadas={'MUT-R1_conflicto_como_inscrito': True, 'MUT-R2_sin_R7': True} |
| V-P R2 de M1 frente a la escritura del perfil (B7 vs M1, ordenes A/B, carrera, mutacion sin R2) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | celdas={'P-B7-M1s/A': (10, 10), 'P-B7-M1s/B': (10, 10), 'P-B7-M1a/A': (10, 10), 'P-B7-M1a/B': (10, 10), 'R-C8-B7/A': (10, 10), 'R-C8-B7/B': (10, 10), 'P-B7-M1s/race': (100, 100), 'P-B7-M1a/race': (100, 100), 'R-C8-B7/race': (100, 100)}; mutaciones detectadas={'MUT-P1_M1_sin_R2': True, 'MUT-C8-R2': True, 'MUT-V13-C8P': True} |
| V-38 escenarios concurrentes de v0.3.8 (revocacion, organizacion, ...; ordenes A/B, carrera, mutaciones) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | celdas={'T-REV-B7/A': (10, 10), 'T-REV-B7/B': (10, 10), 'T-REV-B3/A': (10, 10), 'T-REV-B3/B': (10, 10), 'T-ORG-B7/A': (10, 10), 'T-ORG-B7/B': (10, 10), 'T-USE-1/A': (10, 10), 'T-USE-1/B': (10, 10), 'T-USE-2/A': (10, 10), 'T-USE-2/B': (10, 10), 'T-USE-3/A': (10, 10), 'T-USE-3/B': (10, 10), 'T-REV-C6/A': (10, 10), 'T-REV-C6/B': (10, 10), 'T-MODE-4/A': (10, 10), 'T-MODE-4/B': (10, 10), 'T-ORG-C6/A': (10, 10), 'T-ORG-C6/B': (10, 10), 'R-C6-AUTO-C8/A': (10, 10), 'R-C6-AUTO-C8/B': (10, 10), 'R-C6-C8/A': (10, 10), 'R-C6-C8/B': (10, 10), 'R-C6-M1/A': (10, 10), 'R-C6-M1/B': (10, 10), 'T-ACT-C6/A': (10, 10), 'T-ACT-C6/B': (10, 10), 'P-B7-C6/A': (10, 10), 'P-B7-C6/B': (10, 10), 'T-ACT-B3/A': (10, 10), 'T-ACT-B3/B': (10, 10), 'T-CAP-1/A': (10, 10), 'T-CAP-1/B': (10, 10), 'T-CAP-2/A': (10, 10), 'T-CAP-2/B': (10, 10), 'T-CAP-3/A': (10, 10), 'T-CAP-3/B': (10, 10), 'T-CAP-4/A': (10, 10), 'T-CAP-4/B': (10, 10), 'T-PACK-1/A': (10, 10), 'T-PACK-1/B': (10, 10), 'T-PACK-2/A': (10, 10), 'T-PACK-2/B': (10, 10), 'CON-38p/A': (10, 10), 'CON-38p/B': (10, 10), 'CON-38q/A': (10, 10), 'CON-38q/B': (10, 10), 'T-C4-ARCH/A': (10, 10), 'T-C4-ARCH/B': (10, 10), 'T-C3-ARCH/A': (10, 10), 'T-C3-ARCH/B': (10, 10), 'T-REV-B7/race': (100, 100), 'T-REV-B3/race': (100, 100), 'T-ORG-B7/race': (100, 100), 'T-USE-1/race': (100, 100), 'T-USE-2/race': (100, 100), 'T-USE-3/race': (100, 100), 'T-REV-C6/race': (100, 100), 'T-MODE-4/race': (100, 100), 'T-ORG-C6/race': (100, 100), 'R-C6-AUTO-C8/race': (100, 100), 'R-C6-C8/race': (100, 100), 'R-C6-M1/race': (100, 100), 'T-ACT-C6/race': (100, 100), 'P-B7-C6/race': (100, 100), 'T-ACT-B3/race': (100, 100), 'T-CAP-1/race': (100, 100), 'T-CAP-2/race': (100, 100), 'T-CAP-3/race': (100, 100), 'T-CAP-4/race': (100, 100), 'T-PACK-1/race': (100, 100), 'T-PACK-2/race': (100, 100), 'CON-38p/race': (100, 100), 'CON-38q/race': (100, 100), 'T-C4-ARCH/race': (100, 100), 'T-C3-ARCH/race': (100, 100)}; mutaciones detectadas={'MUT-REV-B7-R6': True, 'MUT-REV-B3-R6': True, 'MUT-ORG-B7': True, 'MUT-USE': True, 'MUT-MODE': True, 'MUT-C6-R3': True, 'MUT-C6-SLOT': True, 'MUT-C6-R2': True, 'MUT-B3-R3': True, 'MUT-38P-R3': True, 'MUT-38Q-R4': True, 'MUT-H26-R4': True, 'MUT-CAP-R4K': True} |
| V-I reinscripcion, idempotencia, relaciones multi-tenant y TURN_END (casos secuenciales) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | 339 casos x 10; todos PASS |
| V-T instante efectivo (T-P2-1, T-P2-2, T-P2-3, T-C6-1, T-F1-1, T-INV-1) | **NO EJECUTADO** |  |
| V-A1 aislamiento de la mezcla (regresion int19 -> mix, control negativo, CLI con race reutilizada) | **NO EJECUTADO** |  |
| V-V13 auditoria de V13 al comienzo y al final de cada etapa (DR7-1) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | 10 etapas auditadas; con V13 rota: ninguna |
