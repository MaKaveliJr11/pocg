# Veredicto PoC-G (perfil `smoke`, mecanismo `advisory`)

**Global:** INCONCLUSA: faltan las pruebas de validez del arnes

_Instancia PostgreSQL 16.15 local; no es una validacion de Supabase._

## Procedencia de las etapas

| Etapa | Commit del arnes | Semilla | Conservada de |
|---|---|---|---|
| starvation | 65146e5cea | 1001 | — (ejecutada aqui) |

Commit probado: `65146e5ceaab86034ebf0e82b1b22a6b1feec63c`

## Validez del arnes

- C1_comportamientos: **NO EJECUTADO**
- deadlock_deliberado_40P01: **NO EJECUTADO**
- mutaciones: **NO EJECUTADO**

## Criterios (C.9 sin cambios; V-ADV, V-K, V-R, V-P, V-I, V-T y V-A1 adicionales)

| Criterio | Estado | Detalle |
|---|---|---|
| C9-1 invariantes V1-V4,V6 y V5 (CON-36..40, ambos ordenes y carrera libre) | **NO EJECUTADO** | iteraciones con violacion=0 |
| C9-2 bloqueo esperado observado en el 100% de deterministas | **NO EJECUTADO** | observado 0/0 |
| C9-3 0 interbloqueos (40P01) en todas las ejecuciones normales | **NO EJECUTADO** | 40P01 por SQLSTATE=0; 'deadlock detected' en log del servidor (ventanas de etapas normales)=0; FALTAN: deterministas incompletas o no ejecutadas; carrera libre incompleta o no ejecutada; mezcla 2 x 30 min no ejecutada; STARV-E8a W=8: 20/20 intentos ejecutados; STARV-C3 W=8: 20/20 intentos ejecutados; STARV-E8a W=32: 20/20 intentos ejecutados; STARV-C3 W=32: 20/20 intentos ejecutados; STARV-E8a W=128: 20/20 intentos ejecutados; STARV-C3 W=128: 20/20 intentos ejecutados |
| C9-4 0 errores 55P03 en deterministas | **NO EJECUTADO** | 55P03=0 |
| C9-5 resultado de cada orden coincide con la tabla de C.6 (D-1 y D-3 aprobadas; D-2 y D-4 declaradas) | **NO EJECUTADO** | discrepancias=0 |
| C9-6 INT-19: detecta las 5 corrupciones y 0 hallazgos con datos validos | **NO EJECUTADO** |  |
| C9-7 inanicion de E8a y C3: >=99,9% < T_max y ninguno sin completar en 60 s | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | STARV-E8a W=8: 20/20 intentos, bajo T_max=100.00%, max=0.24s; STARV-C3 W=8: 20/20 intentos, bajo T_max=100.00%, max=0.12s; STARV-E8a W=32: 20/20 intentos, bajo T_max=100.00%, max=0.60s; STARV-C3 W=32: 20/20 intentos, bajo T_max=100.00%, max=0.16s; STARV-E8a W=128: 20/20 intentos, bajo T_max=100.00%, max=0.72s; STARV-C3 W=128: 20/20 intentos, bajo T_max=100.00%, max=0.19s |
| Mezcla de operaciones (C.10): 2 ejecuciones | **NO EJECUTADO** |  |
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
| V-A1 aislamiento de la mezcla (regresion int19 -> mix, control negativo, CLI con race reutilizada) | **NO EJECUTADO** |  |
| V-V13 auditoria de V13 al comienzo y al final de cada etapa (DR7-1) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | 1 etapas auditadas; con V13 rota: ninguna |
