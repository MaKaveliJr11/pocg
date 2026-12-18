# Cambios en `DISENO_v038.md`: de la revisión 5 a la revisión 6

- **Origen:** `AUDITORIA_DR5.md` (hallazgos H-1 a H-10, propuestas E-1 a E-9) y tus instrucciones para la revisión 6.
- **Commit base:** `bbfeaee`, sin modificar. Ningún archivo del repositorio se ha tocado.
- **Revisión 5 y su changelog:** intactos en `scratchpad/v038r5/`.
- **Nada se ha ejecutado:** ni SQL, ni pruebas, ni batería. Todo el SQL de la revisión 6 es **SQL de referencia propuesto, no
  ejecutado ni aplicado**. Todas las pruebas nuevas son **pruebas futuras propuestas**.

## 1. Clasificación usada

| Clave | Tipo de cambio |
|---|---|
| **DOC** | Corrección documental: aclara o corrige un texto sin cambiar el comportamiento especificado |
| **NORM** | Especificación normativa nueva: añade o cambia una obligación del diseño |
| **SQL** | SQL de referencia propuesto, no ejecutado ni aplicado |
| **TEST** | Prueba o mutación futura propuesta, no ejecutada |
| **ND** | Aspecto no demostrado, declarado como pendiente |

## 2. Cambios por sección

| # | Sección | Cambio | Tipo | Origen |
|---|---|---|---|---|
| C-1 | Cabecera | Revisión 6; base, commit, alcance y aviso de que el SQL no se ha ejecutado | DOC | — |
| C-2 | §0 | DR6-1 (separación de roles), DR6-2 (READ COMMITTED), DR6-3 (inyección de corrupción con `pocg_fixture` + `replica`). DR5-1/2/3 reformuladas, siguen pendientes | NORM | E-1, E-8 |
| C-3 | §1 | Estados con las columnas reales; terminología: membresía «viva» (`anonymized_at IS NULL`), «no `pending`», «prohibida». Tabla de capas de protección de V13: integridad (T-V13-1/2), coordinación (R2 + G-V13a/b/c), detección (consulta global de B7), verificación (posterior al commit) | DOC + NORM | E-1, E-2 |
| C-4 | §2 | Contrato de respuesta de C6: `membership_status` y `enrollment_status` **obligatorios** en todo resultado T/I; **no** son una autorización; F1 decide el acceso; `OK` puede dejar la inscripción `active` (U1, U7) o `pending` (I1, A1, A2, A4, A7, U4) | NORM | E-4, H-1 |
| C-5 | §6.2.1 | Papel de cada mecanismo: T-V13 garantiza, la guardia coordina y **comprueba sin adquirir** los bloqueos, B7 detecta | DOC | E-2, H-4 |
| C-6 | §6.2.2 | Nueva demostración formal: lema 1 (monotonía del perfil), lema 2 (sin borrado ni recreación por `pocg_app`; FK NO ACTION), lema 3 (casos de lectura de T-V13-2: `active` confirmado, `provisioned` confirmado, transición concurrente, inserción sin confirmar, perfil inexistente, borrado concurrente con FK, UPDATE). Teorema con casos a–d; el caso c se apoya en la clave foránea, **no** en G-V13a | NORM (diseño) + ND (no ejecutada) | E-2, H-5 |
| C-7 | §6.2.3 | Alcance de la consulta global de B7: **solo** detecta corrupción previa. Consulta, índice («puede servirla»; no se afirma que la optimice), orden de B7 1–13. El perfil se escribe antes que S (verificado leyendo `ops.py:512-513` en `bbfeaee`) | DOC + NORM | E-3, H-7 |
| C-8 | §7.3 | N3 pasa a **alias** de I5/A14/U14 y no cuenta. Recuento: **44 filas + 3 variantes** (N1, N2, N4). La prueba heredada C6-34 se **conserva** | DOC | E-5, H-2 |
| C-9 | §7.3.6 | Tabla de reintentos `I-C6-retry-*`: I1→I3, A1→A6, A2→A6, A7→A9, U1→U10, U2→U6, U4→U6, U7→U10, U8→U9; extras I2, A3, A4, A5, A8, U3, U5; variantes `-lastuse`, `-capfull` y `-revoked` (esta última no es un reintento puro: da G2) | TEST | E-6, H-3 |
| C-10 | §7, §8 | El campo de respuesta se comprueba también en R-C6-AUTO-C8; §8 menciona N3 como alias | DOC + TEST | E-4 |
| C-11 | §9 | Las filas de capacidad `pending → active` y `removed → active` citan T-V13-2 (permanente) además de G-V13c | DOC | E-1 |
| C-12 | §12.1 | La guardia **comprueba** la posesión de bloqueos y **no** los adquiere. G-V13a = regla de B5; G-V13b sin cambios; **G-V13c sin cambios**: posesión de R2 **y** comprobación del valor (redundante con T-V13-2, defensa en profundidad) | DOC | E-1, H-4 |
| C-13 | §12.2 | Funciones y disparadores `pocg_v13_profile_check` / `pocg_a_v13_profile` (T-V13-1) y `pocg_v13_membership_check` / `pocg_a_v13_membership` (T-V13-2): SECURITY INVOKER, `search_path` fijo, SQLSTATE 23514 con restricciones `v13_*`, REVOKE de PUBLIC | **SQL** | E-1 |
| C-14 | §12.2 | Tabla de aspectos: eventos (incluye ON CONFLICT, MERGE, COPY; no TRUNCATE ni DELETE), predicados, NULL, perfil desconocido (falla cerrada), orden alfabético de disparadores, INVOKER frente a DEFINER, `search_path`, RLS futura, permisos | NORM + ND (EXECUTE en el momento del disparo) | E-1 |
| C-15 | §12.3 | Roles `pocg_owner` (NOLOGIN, propietario), `pocg_app` (operaciones), `pocg_fixture` (inyección, `GRANT SET ON PARAMETER session_replication_role`), `postgres`. Matriz de privilegios: ALTER, DISABLE TRIGGER, sustitución de funciones, `session_replication_role`, superusuario, `pocg.guard`, escrituras directas. Condición de aceptación y su cadena. Lista de actores fuera del modelo de amenaza | NORM + SQL + ND | E-1, DR6-1, DR6-3 |
| C-16 | §12.4 | READ COMMITTED como requisito del protocolo; tabla de los puntos del protocolo que REPEATABLE READ rompería | NORM | E-8, H-9 |
| C-17 | §12.1 | Evaluación de H-10/E-9: **no adoptada**. Reduciría la cobertura de la reactivación de M1 (`removed → active`). Hay que reevaluarla si se modela A4 | DOC | E-9, H-10 |
| C-18 | §12.5 | Compatibilidad con B5, B7, C8, M1, C6, E8a (un solo UPDATE a `removed` + anonimización: T-V13-2 no actúa porque `anonymized_at` deja de ser nulo), fixtures y `behaviors.py` | DOC + ND | — |
| C-19 | §13 | V13/V14 por operación; MUT-V13-PERM-OFF; cuatro configuraciones (guardia activa o no × T-V13 instalado o no) | NORM + TEST | E-1 |
| C-20 | §16 | Comprobaciones previas al commit: aislamiento, escrituras, postcondición, campos de respuesta de C6 contra la base de datos, recuentos, V5. Posterior al commit: V13 por perfil. Nueva mutación MUT-C6-STATUS | NORM + TEST | E-4, E-8 |
| C-21 | §17 | Decisiones conservadas; tabla de impacto | DOC | — |
| C-22 | §18 | V11, V12 y V14 sin restricción permanente (ND); nueva desviación **O-28** (T-V13 y roles son adiciones de la PoC) | DOC + ND | — |
| C-23 | §19 | Ficheros que cambiarán **al implementar** (no ahora): `sql/v13_permanent.sql`, roles en `pg_start.sh`, DSN en `config.py`/`db.py`, propiedad en `harness.py`, fixtures como `pocg_fixture`, pgbench `-U pocg_app`. Riesgos. Requisitos 1–6 del gate de Supabase | NORM | E-8 |
| C-24 | §20 | DA-1 a DA-7 aprobadas; pendientes: DR5-1/2/3, DR6-1/2/3, con alternativas | DOC | — |
| C-25 | §21 | Sin contradicciones internas detectadas; aspectos no demostrados ND-1 a ND-6 | ND | — |
| C-26 | §22.1 | R-C8-B7 + MUT-V13-C8P en las cuatro configuraciones (23514 / 23514 / **PX001** / solo la comprobación posterior al commit). R-B7-UNGUARDED con los órdenes A, A′ (punto de retención nuevo tras las escrituras de B7), B, carrera y MUT-V13-PERM-OFF | TEST | E-7, H-8 |
| C-27 | §22.2 | COV-guard: G-V13c con los cuatro estados prohibidos, por INSERT y UPDATE (valor probado en un esquema con T-V13 desactivado); I-ISO-1; **INT-V13-perm**: casos `neg-*`, `byp-*`, `perm-exec`, `pos-*`, `fixture-replica` y la regla para distinguir los errores (solo 23514 con la restricción `v13_*` esperada es PASS; 42501 o 23503 en `neg-*`/`pos-*` = ARNÉS INVÁLIDO; 42501 es lo esperado en `byp-*`) | TEST | E-6, H-6 |
| C-28 | §22.4 | INT-V13-perm se añade a la batería formal, en la instalación | TEST | E-1 |

## 3. Resolución de los hallazgos

| Hallazgo | Resolución en la revisión 6 | Estado |
|---|---|---|
| H-1 `OK` de C6 ambiguo | Campos obligatorios; no son una autorización (C-4, C-20) | Resuelto en el diseño; prueba futura |
| H-2 N3 duplica filas | Alias; 44 + 3 (C-8) | Resuelto |
| H-3 Sin reintentos de C6 | `I-C6-retry-*` (C-9) | Prueba futura |
| H-4 La guardia no es una garantía | T-V13-1/2 permanentes + roles (C-12 a C-15) | Diseño; **no demostrado** hasta INT-V13-perm |
| H-5 G-V13a no interviene en V13 | Caso c por la FK (C-6) | Resuelto en la demostración |
| H-6 G-V13c solo cubre `active` | COV-guard con los cuatro estados, con guardia y sin ella (C-27) | Prueba futura |
| H-7 B7 global solo detecta lo previo | Alcance acotado (C-7) | Resuelto |
| H-8 Sin pruebas de concurrencia | R-C8-B7 + MUT-V13-C8P, R-B7-UNGUARDED (C-26) | Prueba futura |
| H-9 Aislamiento no fijado | DR6-2 (C-16, C-20) | Pendiente de aprobación |
| H-10 G-V13c sin cambio de estado | No adoptada (C-17) | Cerrado con justificación |

**Propuestas:** E-1 a E-8 incorporadas; E-9 evaluada y **no adoptada**. E-4 se adopta en su forma de campos (no códigos
distintos); la alternativa queda en §20.2.

## 4. Lo que se conserva

- DA-1 a DA-7 (aprobadas), D1, X3, V13 (estricta) y V14: sin cambios.
- Ninguna prueba, mutación ni escenario eliminado. C6-34 se conserva aunque N3 sea un alias.
- Comportamiento de C6 `code_auto` (DR5-1): sin cambios; solo cambia el contrato de respuesta.
- G-V13c: sin cambios (posesión de R2 y comprobación del valor).

## 5. Lo que no se afirma

- Que T-V13-1/2 funcionen: es SQL propuesto, no compilado ni ejecutado (ND-1).
- Que PostgreSQL 16 compruebe EXECUTE al disparar (ND-2), ni que `GRANT SET ON PARAMETER` funcione en la instancia (ND-3).
- Que V13 resista a roles fuera del modelo de amenaza (superusuario, `pocg_owner`, `pocg_fixture` en `replica`, DDL) (ND-4).
- Que los fixtures actuales no creen el estado prohibido fuera de la inyección (ND-5).
- Que V11, V12 y V14 resistan escrituras directas sin guardia (ND-6).
- **En `bbfeaee`, `pocg_test` es propietario y puede desactivar disparadores.** La condición de aceptación solo se cumple tras
  implementar DR6-1.
- Nada de esto es una validación de Supabase.
