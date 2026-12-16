# Veredicto PoC-G (perfil `smoke`)

**Global:** RECHAZADA en esta instancia local por: C9-7

_Instancia PostgreSQL local; no es una validacion de Supabase._

## Validez del arnes

- C1_comportamientos: **OK**
- deadlock_deliberado_40P01: **OK**
- mutacion_E8a_sin_R3: **OK**
- mutacion_E8a_sin_R4: **OK**

## Criterios de C.9

| Criterio | Estado | Detalle |
|---|---|---|
| C9-1 invariantes V1-V4,V6 y V5 (CON-36..40, ambos ordenes y carrera libre) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | iteraciones con violacion=0 |
| C9-2 bloqueo esperado observado en el 100% de deterministas | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | observado 220/220 |
| C9-3 0 interbloqueos (40P01) en todas las ejecuciones normales | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | 40P01 por SQLSTATE=0; 'deadlock detected' en log del servidor (ventanas de etapas normales)=0 |
| C9-4 0 errores 55P03 en deterministas | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | 55P03=0 |
| C9-5 resultado de cada orden coincide con la tabla de C.6 (con las desviaciones D-1..D-4 declaradas) | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | discrepancias=0 |
| C9-6 INT-19: detecta las 5 corrupciones y 0 hallazgos con datos validos | **APROBADO (local)** | {"INT-19-corruption-a": "PASS", "INT-19-corruption-b": "PASS", "INT-19-corruption-c": "PASS", "INT-19-corruption-d": "PASS", "INT-19-corruption-e": "PASS"} |
| C9-7 inanicion de E8a y C3: >=99,9% < T_max y ninguno sin completar en 60 s | **RECHAZADO** | STARV-E8a W=8: 1/20 intentos, bajo T_max=0.00%, max=90.00s; STARV-C3 W=8: 20/20 intentos, bajo T_max=100.00%, max=0.81s; STARV-E8a W=32: 1/20 intentos, bajo T_max=0.00%, max=90.00s; STARV-C3 W=32: 1/20 intentos, bajo T_max=0.00%, max=90.00s; STARV-E8a W=128: 1/20 intentos, bajo T_max=0.00%, max=90.00s; STARV-C3 W=128: 1/20 intentos, bajo T_max=0.00%, max=90.01s |
| Mezcla de operaciones (C.10): 2 ejecuciones | **SIN FALLOS EN LA MUESTRA (no es aprobacion)** | run0: ops=16628 V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0}; run1: ops=13664 V={'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0, 'V6': 0} |
