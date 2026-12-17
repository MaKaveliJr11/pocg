# Cambios de `DISENO_v038.md`: revisión 2 → revisión 3

No se ha modificado código. Las referencias «§» son de la revisión 3.

## 1. Contradicciones encontradas y cómo se resolvieron

| # | Contradicción (revisión 2) | Resolución (revisión 3) | Cambia |
|---|---|---|---|
| C-1 | **B7:** el §1 decía «B7 siempre produce una transición» e incluía `ALREADY_ENROLLED` como T, pero ese caso exigía una membresía `pending` con la inscripción `active` | Matriz exhaustiva B7-1 a B7-15 (§5). B7 **no tiene categoría I**: su éxito exige `provisioned` + `pending`, así que siempre cambia el perfil y la membresía. El reintento tras el éxito es E (`INVITATION_INVALID`). `ALREADY_ENROLLED` de B7 era inalcanzable y se elimina | Contrato de B7; casos V-I |
| C-2 | **P-B7-B5** contradecía al maestro: B5 exige «no tener perfil ni membresías previas», así que no puede actuar sobre un perfil existente | B5 **crea** el perfil (§4); no puede chocar con B7 sobre el mismo perfil. V-P pasa a **P-B7-M1a** (sin cambios) + **P-B7-C6** (nueva: C6 lee el estado del perfil bajo R2 C mientras B7 lo activa), con MUT-P2 | V-P, mutaciones |
| C-3 | **B5 con `ALREADY_MEMBER` (I):** imposible con un perfil nuevo | B5: solo T o E; reintento → `VALIDATION_FAILED` (§4). Guardia nueva: el INSERT de `profiles` exige R2 X | Contrato de B5, guardia |
| C-4 | **C6 en `invite_only` leía el perfil sin R2** y descubría la membresía sin la ranura: lecturas sin protección | C6 toma **siempre** R2 C y la ranura. R1² solo fuera de `invite_only` (§6.4, §10) | Protocolo de C6; omisiones COV |
| C-5 | **Membresía retirada con inscripción `pending`** (y `pending` con `active`): estado sin definir | Invariante **V14** (§1): es inalcanzable con las operaciones del sistema. Si aparece por corrupción: `INTERNAL` (E, sin escrituras) en C6 y B7, y V14 lo detecta | Invariantes, INT-19, filas C6-30, C6-31, B7-14, B7-15 |
| C-6 | Faltaba la regla «perfil `provisioned` solo con membresías `pending`» (X1) | Invariante **V13** (§1) | Invariantes, INT-19 |
| C-7 | **Casos 14 y 27 duplicados:** el 27 era un subconjunto del 14, sin diferencia semántica | El 27 se elimina; la subvariante queda dentro de C6-15. Tabla renumerada C6-1 a C6-31; §7 y §19 actualizados | Tabla C6, conteos de pruebas |
| C-8 | El §A.2 tenía filas I que podían ir acompañadas de un cambio de membresía (C6 con inscripción `pending` y membresía por reactivar) | La idempotencia solo se da cuando **ninguna** entidad cambia (§6.2, paso 5). Toda fila que toca la membresía es T. El código del resultado describe la inscripción y `membership_change` describe la membresía | Tabla C6, §2 |
| C-9 | **B3 `ALREADY_ENROLLED` era I**, pero consume la invitación | Es **T** (§2, §9.2) | Categoría de B3 |
| C-10 | **R-UN-B7 (v0.3.7)** usaba una membresía `suspended` con la inscripción `active`, que con X1 viola V14 | Se rehace con `pending` + `provisioned` + inscripción `pending` (A: `PROMOTED`/`OK`; B: `OK`/`REACTIVATED`) | Escenario y resultados esperados de R-UN-B7 |
| C-11 | **M1 con `klass` sobre una membresía `pending`:** crearía una inscripción `active` que viola V14 | Ese caso → `INVALID_STATE_TRANSITION` (E). `klass` con `target pending` → `VALIDATION_FAILED` (§9.1) | Contrato interno de M1 |
| C-12 | **C8** exigía un estudiante `active`, pero el maestro dice que aprobar activa la membresía `pending` | C8 acepta S `active` o `pending` y activa ambas (§9.2) | Contrato de C8 |
| C-13 | Las transiciones `suspended` → `active` y `removed` → `active` no estaban en la matriz de capacidad | Todas las transiciones con su Δcap, bloqueo, guardia y prueba (§8.2, §8.3) | Pruebas `I-CAP-*` |
| C-14 | V11 solo se comprobaba al final | Comprobación antes y después de **cada** commit en las etapas de capacidad y concurrencia, y en cada operación relevante de la mezcla (§8.4) | Arnés |
| C-15 | No se probaba que el estado de la clase y de la organización leídos por C6 estuvieran serializados | T-ACT-C6 y T-ORG-C6 (§6.4) | Escenarios nuevos |
| C-16 | Faltaba demostrar formalmente que el modo no cambia | Argumento de 4 pasos + T-MODE-4 (§6.4) | — |
| C-17 | Faltaba una mutación de «I con escrituras» | MUT-H26-IDEMW (§13) | Mutaciones |
| C-18 | §5 (traducción M1 → B5) daba `ALREADY_MEMBER` para B5 | Imposible: se elimina (§9.1) | — |
| C-19 | En `max_uses`, el reingreso con membresía retirada podía leerse como dos consumos | **Un solo uso** por operación que crea o reactiva la inscripción (§7) | Regla de usos |
| C-20 | Las alertas de D5-b no tenían dónde registrarse | Se registran en el resultado; no hay sistema de alertas (limitación, §15) | — |

**Decisiones anteriores:** comprobé que ninguna se ha perdido (tabla del §14). Dos cambian **por consecuencia** de X1/R-1 y quedan
explícitas:

- la excepción B5 de D5 (v0.3.7) la sustituye la operación B5 pública;
- el `ALREADY_ENROLLED` de B7 (D3 de v0.3.7) solo existía en un estado que ahora es inválido.

## 2. Contratos y pruebas que cambian respecto a la revisión 2

**Contratos:**

- B5: crea perfil y membresía; sin I.
- B7: sin I; `INTERNAL` por integridad.
- C6: R2 C y ranura siempre; filas de integridad.
- C8: acepta la membresía `pending`.
- M1: `klass` con membresía `pending` → E.
- B3 `ALREADY_ENROLLED` pasa a ser T.

**Invariantes:** se añaden V13 y V14.

**Pruebas:**

| Cambio | Pruebas |
|---|---|
| Nuevas | P-B7-C6, MUT-P2, T-ACT-C6, T-ORG-C6, T-CAP-5, R-C6-C8, R-C6-M1, MUT-H26-IDEMW, casos de integridad corrupta, `I-CAP-*` |
| Rehechas | R-UN-B7 |
| Eliminadas | P-B7-B5 (inalcanzable) y la fila duplicada 27 |

Ninguna mutación anterior se elimina.

## 3. Decisiones abiertas

**Ninguna de diseño.** Queda pendiente tu autorización para implementar.

**Propuestas sin aprobación explícita** (las marco para tu revisión):

- `INTERNAL` por integridad en C6 y B7 (O-23).
- C6 rechaza una membresía `suspended` en los modos con código.
- M1 con `klass` sobre una membresía `pending` → `INVALID_STATE_TRANSITION`.

## 4. Riesgos que la PoC no demuestra

- Funciones reales en Supabase (`SECURITY DEFINER`, RLS, *pooler* en modo transacción con bloqueos de aviso, latencia).
- El coste de la capacidad en producción con organizaciones grandes y altas en lote.
- La creación de membresías por B3 (X2).
- El modelo de planes real.
- A4.
- La probabilidad de colisión de claves de 56 bits a escala.
- `audit_events`, alertas, límite de tasa y `claim_nonce`.
- Los relojes de varios servidores.

Detalle en el §18.2 del diseño.
