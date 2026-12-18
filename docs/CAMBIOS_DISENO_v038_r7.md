# Cambios en `DISENO_v038.md`: de la revisión 6 a la revisión 7 (correctiva)

- **Origen:** auditoría independiente de la revisión 6 (puntos 1 a 7 de tu solicitud).
- **Commit base:** `bbfeaee`, sin modificar. Ningún fichero del repositorio se ha tocado.
- **Revisión 6 y su changelog:** intactos en `scratchpad/v038r6/`.
- **Nada se ha ejecutado:** ni SQL, ni pruebas, ni batería. El SQL nuevo (VOLATILE, comprobaciones de roles, V13-AUDIT) es **SQL
  de referencia propuesto, no ejecutado ni aplicado**.
- **Alcance:** revisión correctiva. Solo cambian las secciones afectadas; el resto del documento es el de la revisión 6.

## 1. Etiquetas

| Etiqueta | Significado |
|---|---|
| **[Código]** | Hecho comprobado leyendo `bbfeaee` (fichero y línea) |
| **[Doc PG]** | Tomado de la documentación de PostgreSQL; **no** comprobado empíricamente |
| **[Diseño]** | Propuesta de diseño |
| **[Pendiente]** | Requiere una prueba empírica o tu decisión |
| **DOC / NORM / SQL / TEST / ND** | Corrección documental / especificación normativa nueva / SQL de referencia propuesto / prueba futura propuesta / aspecto no demostrado (igual que en la revisión 6) |

## 2. Cambios

| # | Punto | Secciones | Cambio | Motivo | Tipo |
|---|---|---|---|---|---|
| R7-1 | 1 | §6.2.2 | El teorema «ninguna transacción de `pocg_app` puede confirmar un estado que viole V13» se **retira por falso** y se sustituye por la **propiedad de preservación** Viol(σ₁) ⊆ Viol(σ₀), con hipótesis H1–H5 y el corolario (si V13 se cumple al comienzo, se cumple después de cada commit). Se añade el contraejemplo y los casos (a)–(d); el (d) es la corrupción que persiste | Contraejemplo de la auditoría: corrupción previa + transacción que no toca esas filas | DOC + NORM |
| R7-2 | 1 | §1, §6.2.1, §6.2.2 | Tabla de **prevención / detección / reparación**. La reparación **no** la hace ningún mecanismo del diseño | Separación pedida | DOC |
| R7-3 | 1 | §6.2.2 (H5, lema 2, lema 3) | **Hueco nuevo, detectado en esta revisión:** un perfil borrado y **recreado** `provisioned` con el mismo id entre la lectura de T-V13-2 y la comprobación de la clave foránea. Se excluye con la hipótesis **H5** (nadie borra ni recrea perfiles con operaciones en curso). El comportamiento de la clave foránea en ese caso **no** se afirma | Rigor de la demostración | NORM + ND |
| R7-4 | 1 | §6.2.3 | La consulta global de B7 solo detecta la corrupción **de su perfil** y **no repara**: la fila sigue y V13-AUDIT la sigue señalando | Aclarar el alcance | DOC |
| R7-5 | 1 | §16, §0 (DR7-1), §22.3, §22.4 | **V13-INI**: auditoría completa al comienzo de cada batería, etapa, escenario e iteración; **V13-AUDIT** completa al final. Esperado: vacío, o exactamente lo inyectado. Si no → ARNÉS INVÁLIDO. Consulta de referencia | Garantizar el estado inicial limpio | NORM + SQL |
| R7-6 | 1 | §22.2, §13 | **INT-V13-PRE**: inyección, operación ajena (C6 de otro usuario), la corrupción persiste y la auditoría la detecta; `neg-corrupt-touch`, B7 detecta; control negativo **MUT-V13-AUDIT-OFF** | Escenario documental pedido | TEST |
| R7-7 | 1 | §1, §12.3, §13, §16, §18.1, §19.4, §20, §21 | Todas las afirmaciones que dependían del teorema dicen ahora «no introduce una violación **nueva**». Condición de aceptación reformulada. Requisito 7 del gate de Supabase (auditar los datos reales antes de instalar las restricciones) | Coherencia con R7-1 | DOC |
| R7-8 | 2 | §12.3 | [Código] `pocg_test` **no es superusuario** (`pg_start.sh:48`) pero **sí es propietario** de la base de datos (`pg_start.sh:50`) y de los esquemas (`harness.py:125`, `coverage.py:507`, `int19.py:128, 151, 178`), y por tanto de las tablas, funciones y disparadores. Lista de las 12 referencias a `pocg_test` | Precisión pedida | DOC |
| R7-9 | 2 | §12.3.1 | Retirada de `pocg_test`: `ALTER DATABASE … OWNER`, esquemas `AUTHORIZATION pocg_owner`, `REASSIGN OWNED` + `DROP OWNED` en cada base de datos, `DROP ROLE pocg_test` (preferido, porque falla cerrado) o `NOLOGIN` + `REVOKE`; DSN y comprobación de `current_user` | Cierre documental de DR6-1 | NORM |
| R7-10 | 2 | §12.3.2 | Comprobaciones R1–R6: pertenencias (`MEMBER`, `USAGE`, `SET`), atributos, propiedad, privilegios que permiten eludir T-V13, disparadores habilitados y funciones, `pg_parameter_acl`. Análisis estático | Lo mismo | SQL + NORM |
| R7-11 | 2 | §22.2 | INT-V13-perm: `role-member`, `role-set`, `role-setrole-{owner, fixture, inject, postgres}`, `role-attrs`, `own-objects`, `own-privs`, `own-trg`, `dsn-current-user`, `dsn-pocgtest-fails`, `guard-nomonitor`; se ejecuta al comienzo de **cada** batería | Casos negativos pedidos | TEST |
| R7-12 | 2 | §12.3 | `pocg_app` deja de ser miembro de `pg_monitor`; queda pendiente comprobar que la guardia funciona sin él | Mínimo privilegio | NORM + ND |
| R7-13 | 3 | §12.3.3, §0, §20 | Evaluación de un rol único (DR6-3) frente a dos roles (**DR6-3b**: `pocg_fixture` sin `replica` + `pocg_inject`). **Recomendación DR6-3b**, sin cambiar DR6-3 por mi cuenta. Riesgo residual de cada una. Procedimiento obligatorio: explícito, transaccional (`SET LOCAL`), registrado y comprobado después | Punto 3 | NORM |
| R7-14 | 3 | §12.5, §19.1, §21, §20.3 | **Corrección documental:** [Código] `mix.py:147-148` crea un perfil `pending` con una membresía **`suspended`**, no `pending` como decía la revisión 6. Con X1 violaría V13. Requisito RI-7: crearla `pending` | Error de la revisión 6, descubierto al revisar los fixtures | DOC + NORM |
| R7-15 | 4 | §1, §12.3.4, §18.1, §0 (DR7-2) | `user_id` nulo: **fuera de V13 por definición** (no se cambia). [Código] Los fixtures crean membresías `active` sin perfil (7 sitios); ninguna operación de `ops.py` escribe `user_id` nulo. T-V13-2 sí actúa al **asignar** un perfil (`neg-null-assign`). Recomendación: **limitación declarada** (L-NULL); alternativa T-MEM-NULL | Punto 4 | DOC + NORM |
| R7-16 | 5 | §7.2, §17.1, §20.2 | Garantías del orden (validaciones antes de la idempotencia; revocado y vencido no la aprovechan; sin uso ni capacidad). `ALREADY_PENDING` con el código agotado (I3, A6, U6, U9) es una **extensión** de D5-c, no D5-c literal; queda dentro de DR5-1 y se ofrece la alternativa **DR5-1b** | Punto 5 | DOC |
| R7-17 | 5 | §7.3.6, §22.2 | Nuevas pruebas: `I-C6-retry-expired`, `-expired-pending`, `-revoked-pending`, `-lastuse-expired`, con el reloj `pocg.fixed_clock` ([Código] `schema.sql:90-91`) | Punto 5 | TEST |
| R7-18 | 6 | §12.2 | `VOLATILE` **explícito** en las dos funciones. Filas nuevas: «Volatilidad e instantáneas», «Relación entre instantáneas» (sentencia que dispara, SELECT dinámico, escrituras propias de B7, commits concurrentes) y REPEATABLE READ. Todo marcado **[Doc PG]**, sin prueba empírica. Caso `vol-check` | Punto 6 | SQL + DOC + ND |
| R7-19 | 6 | §0, §12.4, §20.3 | El BEGIN debe ser la **primera sentencia** de la transacción. [Código] Ya lo es: `ops.py:205`, antes de `206`, con `autocommit=True` (`db.py:15`) | Punto 6 | NORM |
| R7-20 | 7 | §20 | Tabla final en cuatro bloques: aprobadas, pendientes de aprobación, requisitos de implementación (RI-1 a RI-11) y pruebas empíricas (PE-1 a PE-12) | Entregable 3 | DOC |
| R7-21 | — | §19.1 | Faltaba `tools/xaudit_dynamic.py:500` (pgbench con `pocg_test`) | Error de la revisión 6 | DOC |
| R7-22 | — | §21 | ND-4 reformulado; ND-5 con un caso conocido; ND-7 a ND-10 nuevos | Pendientes | ND |

## 3. Lo que no cambia

- DA-1 a DA-7, D1, X1–X6, D5-a a D5-d, V13 (definición estricta) y V14.
- El comportamiento de C6 (`code_auto`, D1 y X3) y el de todas las operaciones.
- G-V13a/b/c, R2 y el orden de bloqueos.
- Ninguna prueba, mutación ni escenario eliminado.
- DR5-1/2/3 y DR6-1/2/3 **siguen pendientes**. DR6-3 no se sustituye: DR6-3b es una alternativa recomendada.

## 4. Tabla final de decisiones

| Bloque | Elementos |
|---|---|
| **Ya aprobadas** | DA-1 a DA-7; D1; X1–X6; D5-a a D5-d; R-1 a R-3; H24–H26; V13 estricta; V14 |
| **Requieren tu aprobación** | DR5-1, **DR5-1b** (agotado + pendiente → `ALREADY_PENDING`), DR5-2, DR5-3, DR6-1, DR6-2, DR6-3 **o** DR6-3b (recomendada: DR6-3b), **DR7-1** (V13-INI y V13-AUDIT), **DR7-2** (`user_id` nulo como limitación; alternativa T-MEM-NULL) |
| **Requisitos de implementación** (si se aprueban) | RI-1 `v13_permanent.sql` con `VOLATILE`; RI-2 roles y retirada de `pocg_test`; RI-3 DSN, pgbench y `current_user`; RI-4 BEGIN READ COMMITTED primero; RI-5 `inject_corruption`; RI-6 V13-INI/AUDIT; RI-7 `mix.py:148` a `pending`; RI-8 B7 escribe P antes que S; RI-9 campos de C6; RI-10 H5; RI-11 análisis estático |
| **Requieren prueba empírica** (ninguna ejecutada) | PE-1 `neg-*`/`pos-*`; PE-2 `byp-*`; PE-3 `role-*`/`own-*`/`dsn-*`; PE-4 INT-V13-PRE; PE-5 visibilidad `VOLATILE`; PE-6 `perm-exec`; PE-7 `GRANT SET ON PARAMETER`; PE-8 `pg_has_role('SET')`; PE-9 guardia sin `pg_monitor`; PE-10 reintentos de C6 con revocación y vencimiento; PE-11 I-ISO-1; PE-12 borrado y recreación concurrentes (excluido por H5, sin prueba) |

## 5. Fuentes de las afirmaciones [Doc PG]

- PostgreSQL 16, *Visibility of Data Changes* (disparadores): https://www.postgresql.org/docs/16/trigger-datachanges.html
- PostgreSQL 16, *SPI Visibility of Data Changes*: https://www.postgresql.org/docs/16/spi-visibility.html
- PostgreSQL (versión actual), *Function Volatility Categories*: https://www.postgresql.org/docs/current/interactive/xfunc-volatility.html
- Privilegio `SET` de `pg_has_role` desde v16 (hilo de pgsql-general):
  https://postgresql.org/message-id/CAKFQuwbtBy0AcAcuM1Y8Zivn4SiOg_p0WJD0E%3DTSBz%2BVejuOkg%40mail.gmail.com
