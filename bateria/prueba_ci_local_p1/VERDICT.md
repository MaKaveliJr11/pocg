# Veredicto PoC-G (perfil `smoke`, mecanismo `advisory`)

**Global:** INCONCLUSA: faltan las pruebas de validez del arnes

_Instancia PostgreSQL 16.15 local; no es una validacion de Supabase._

## Procedencia de las etapas

| Etapa | Commit del arnes | Semilla | Conservada de |
|---|---|---|---|
| behaviors | 78ae9d9759 (sucio) | 1001 | — (ejecutada aqui) |
| vscen | 78ae9d9759 (sucio) | 1001 | — (ejecutada aqui) |

## Etapas que NO cuentan (evidencia de otro commit o arbol sucio)

- behaviors: evidencia de un arbol de trabajo sucio
- vscen: evidencia de un arbol de trabajo sucio

Commit probado: `78ae9d97592c317b2d44706f089c91d57d07da54`

## Validez del arnes

- C1_comportamientos: **NO EJECUTADO**
- deadlock_deliberado_40P01: **NO EJECUTADO**
- mutaciones: **NO EJECUTADO**

## Criterios (C.9 sin cambios; V-ADV, V-K, V-R, V-P, V-I, V-T y V-A1 adicionales)

| Criterio | Estado | Detalle |
|---|---|---|
| C9-1 invariantes V1-V4,V6 y V5 (CON-36..40, ambos ordenes y carrera libre) | **NO EJECUTADO** | iteraciones con violacion=0 |
| C9-2 bloqueo esperado observado en el 100% de deterministas | **NO EJECUTADO** | observado 0/0 |
| C9-3 0 interbloqueos (40P01) en todas las ejecuciones normales | **NO EJECUTADO** | 40P01 por SQLSTATE=0; 'deadlock detected' en log del servidor (ventanas de etapas normales)=0; FALTAN: deterministas incompletas o no ejecutadas; carrera libre incompleta o no ejecutada; mezcla 2 x 30 min no ejecutada; inanicion no ejecutada |
| C9-4 0 errores 55P03 en deterministas | **NO EJECUTADO** | 55P03=0 |
| C9-5 resultado de cada orden coincide con la tabla de C.6 (D-1 y D-3 aprobadas; D-2 y D-4 declaradas) | **NO EJECUTADO** | discrepancias=0 |
| C9-6 INT-19: detecta las 5 corrupciones y 0 hallazgos con datos validos | **NO EJECUTADO** |  |
| C9-7 inanicion de E8a y C3: >=99,9% < T_max y ninguno sin completar en 60 s | **NO EJECUTADO** |  |
| Mezcla de operaciones (C.10): 2 ejecuciones | **NO EJECUTADO** |  |
| V-ADV-1 cobertura del protocolo (matriz, auditoria pg_locks, omisiones, guardia de escritura) | **NO EJECUTADO** |  |
| V-ADV-2 bloqueos transaccionales (COMMIT, ROLLBACK, error, excepcion, cancelacion, terminacion) | **NO EJECUTADO** |  |
| V-ADV-3 colisiones de clave (sin perdida de exclusion, sin corrupcion, sin interbloqueo) | **NO EJECUTADO** |  |
| V-K1 E8a NOT_FOUND bloquea por parametro (K1-NF A/B, carrera, mutacion) | **NO EJECUTADO** |  |
| V-K2 alta/reactivacion de membresias (K2-1, K2-1b, K2-2 A/B, carrera, mutaciones) | **NO EJECUTADO** |  |
| V-R reinscripcion y relaciones bajo concurrencia (UNENROLL vs C6/C7/B3/B7, dos reinscripciones, E8a vs reactivacion, ids de otra organizacion) | **NO EJECUTADO** |  |
| V-P R2 de M1 frente a la escritura del perfil (B7 vs M1, ordenes A/B, carrera, mutacion sin R2) | **NO EJECUTADO** |  |
| V-38 escenarios concurrentes de v0.3.8 (revocacion, organizacion, ...; ordenes A/B, carrera, mutaciones) | **INCONCLUSO** |  [etapa vscen: evidencia de un arbol de trabajo sucio] |
| V-I reinscripcion, idempotencia, relaciones multi-tenant y TURN_END (casos secuenciales) | **NO EJECUTADO** |  |
| V-T instante efectivo (T-P2-1, T-P2-2, T-P2-3, T-C6-1, T-F1-1, T-INV-1) | **NO EJECUTADO** |  |
| V-A1 aislamiento de la mezcla (regresion int19 -> mix, control negativo, CLI con race reutilizada) | **NO EJECUTADO** |  |
| V-V13 auditoria de V13 al comienzo y al final de cada etapa (DR7-1) | **NO EJECUTADO** |  |
