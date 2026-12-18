# Cambios de `DISENO_v038.md`: revisión 4 → revisión 5

- **Repositorio:** sin modificar; el commit base sigue siendo `bbfeaee`.
- **Código:** ninguno.
- **Batería:** no se ejecutó.
- **Referencias:** las secciones «§» son de la revisión 5.

## 1. Cambios y justificación

| # | Cambio | Justificación | Secciones |
|---|---|---|---|
| C5-1 | **C6 particionada por modo**: los rechazos previos G1–G6 y tres bloques sin superposición: `invite_only` (I1–I6), `code_with_approval` (A1–A16), `code_auto` (U1–U16); más las variantes N1–N4 | C6-17 mezclaba los dos modos con código y se solapaba con C6-22/C6-23; C6-18/C6-19 dejaban sin definir la membresía `pending` según el modo. Ahora cada combinación (modo, membresía, inscripción, condición) aparece en una sola fila | §7.3 |
| C5-2 | **Contrato funcional por modo** con el texto del maestro, las decisiones que lo acotan y una tabla comparativa | No se escogió una fila: se derivó el comportamiento del contrato de cada modo | §7.1 |
| C5-3 | **`code_auto` conserva lo `pending`** (membresía e inscripción; U4–U6, U9): no promueve ni deja la membresía `active` → `pending`. Con la membresía `pending`, la inscripción nace `pending` | Un estado `pending` con perfil activo solo puede ser una solicitud que espera aprobación (canje con aprobación, reingreso X3/D1 o un cambio de modo). Promoverla saltaría la aprobación y daría a C6 una vía de activación reservada a B7 y C8. V14 impide la inscripción `active` con la membresía `pending`. **DR5-1, por confirmar** | §7.1, §7.3.4, §13 |
| C5-4 | Correspondencia completa entre la revisión 4 y la 5 para C6 | Que ninguna prueba o caso se pierda con la renumeración | §7.3.5 |
| C5-5 | §8 (usos) y §9 (capacidad) reescritos con los identificadores nuevos. Se distinguen «creación o reactivación con membresía reactivada» (+1 uso, no +2) y «`pending` → `pending`» (Δcap 0, sin consultar el límite) | Mantener D1, X3 y D5-a sin ambigüedad | §8, §9 |
| C5-6 | **V13 global en B7: garantía formal con la guardia.** **G-V13a** (un perfil nace `provisioned`), **G-V13b** (solo `provisioned` → `active`), **G-V13c** (una membresía viva no `pending` exige poseer R2 del perfil y que el perfil no esté `provisioned`). Demostración en 4 casos | La guardia de la revisión 4 no restringía los valores de `profiles` ni comprobaba el perfil al escribir membresías: V13 dependía de que las operaciones «lo comprobaran». Ahora hay una restricción real. **DR5-2, por confirmar** | §6.2, §12, §13 |
| C5-7 | **Comprobación defensiva en B7** (paso 5): cualquier otra membresía viva no `pending` del perfil → `INTERNAL`. Sin bloqueos nuevos (justificado), con índice parcial `memberships (user_id)`. Filas **B7-23** y **B7-24**; prueba `I-B7-V13-global`; **MUT-B7-NOGLOBAL** | Con datos corruptos (escritos sin guardia), B7 ocultaría la violación al activar el perfil. **DR5-3, por confirmar** | §6.1, §6.2, §6.3 |
| C5-8 | **V13 se mantiene estricta**, sin cambios. Al aplicarla, B7-17/18/20 se precisan: una S `removed` **sin anonimizar** con perfil `provisioned` también viola V13 → `INTERNAL` (B7-20). Una anonimizada → `INVITATION_INVALID` (B7-17b, nueva) | Durante la revisión consideré relajar V13 para admitir `removed`; lo descarté porque la debilitaría y tú pediste no tocarla. Queda anotado para cuando se modele A4 | §1, §6.1, §6.3 |
| C5-9 | Requisito de orden en B7: perfil antes que la membresía | G-V13c lee el perfil dentro de la misma transacción | §12 |
| C5-10 | La regla de guardia de DA-1 queda **incluida** en G-V13c | Es más general; DA-1 no se altera (§17.1) | §12, §20 |
| C5-11 | Mutaciones nuevas: MUT-C6-AUTO-PROMOTE, MUT-C6-APPROVAL-ACTIVE, MUT-V13-C8P, MUT-B7-NOGLOBAL, MUT-USE-IDEM, MUT-USE-DOUBLE, MUT-CAP-NOCOUNT-PENDING; pruebas COV-guard de G-V13a/b/c; R-C6-AUTO-C8; `I-CAP-c6-pending-full` | Cada defecto que esta revisión corrige debe tener una prueba capaz de detectarlo | §7.4, §8, §9, §13, §22 |
| C5-12 | Desviaciones: **O-27** (`code_auto` no promueve lo `pending`) y D-5 ampliada (índice). Riesgo: G-V13a/b/c no existen en producción → **requisito para el gate de Supabase** | Declarar, no ocultar | §18.2, §19.4, §21 |
| C5-13 | Revisión de impacto completa (matrices, categorías, escrituras, bloqueos, guardias, V1–V14, capacidad, usos, idempotencia, DA-1 a DA-7, pruebas) | Pedido expresamente | §17 |
| C5-14 | Tabla de DA-1 a DA-7 como **aprobadas**; tres decisiones nuevas DR5-1 a DR5-3 marcadas para confirmar | Tu aprobación de la revisión 4 | §20 |

**Pruebas y cobertura:** no se elimina ninguna prueba ni mutación. Las filas de C6 pasan de 34 a 44 (6 G, 6 I, 16 A, 16 U), más
las 4 variantes N. Las de B7 pasan de 22 a 25.

## 2. Decisiones aprobadas

| Id | Estado |
|---|---|
| DA-1 | Aprobada; incorporada (§10). Su regla de guardia queda incluida en G-V13c |
| DA-2 | Aprobada (§5, §6, §11.2) |
| DA-3 | Aprobada (§6, §12) |
| DA-4 | Aprobada (§8) |
| DA-5 | Aprobada (§7.4, §11.2) |
| DA-6 | Aprobada (§9, §11.1) |
| DA-7 | Aprobada (§6.3, §7.3, §11.1) |

**Nuevas, por confirmar:**

- **DR5-1:** `code_auto` no promueve lo que está `pending`.
- **DR5-2:** garantía de V13 con G-V13a/b/c.
- **DR5-3:** comprobación global de V13 en B7.

## 3. Contradicciones abiertas

- **Internas: ninguna.** Revisé las matrices de C6, B7, C8 y M1, las categorías, la guardia, V1–V14, la capacidad, los usos y la
  matriz de pruebas; el detalle está en §17.2.
- **Diferencias declaradas con el maestro:** O-17, O-20, O-24, O-25 y O-27 (nueva).
- **Limitación sin resolver:** V13 frente a una futura retirada sin anonimizar de un estudiante aprovisionado (A4, no modelada).
