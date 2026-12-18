# Evidencia de la etapa 3 de v0.3.8 (modelo de estados X1 y V13 en el arnés)

- **Commit del código:** 2cd7f05 (rama `v038-impl`), árbol limpio.
- **Alcance:** estados X1 (perfil `provisioned`, membresía `pending`) en `schema.sql`; T-V13-1/2 instalados en el arnés; V13 y
  V14 en el verificador; G-V13b y G-V13c en la guardia; B7 (§6, salvo DA-2/DA-3), C8 (DA-1, R-2) y M1 (§11.1, DA-6, DA-7);
  V13-INI/AUDIT por etapa (DR7-1).
- **Fuera de esta etapa (etapa 4):** vencimiento y revocación de invitaciones (DA-2) y REVOKE_INV; B7 con R1 C y organización
  activa (DA-3); membresías por rol (R-1); capacidad (R1²); códigos con `max_uses` y REVOKE_CODE (DA-4, DA-5); modos de C6
  (DR5-1); B5; contratos nuevos de F1, C7, B3, C1, C3, C4 y TURN_END.

## Resultados

| Comprobación | Resultado |
|---|---|
| Batería completa, perfil smoke (16 etapas) | 19 criterios «sin fallos en la muestra», incluido el nuevo **V-V13** (16 etapas auditadas al comienzo y al final; ninguna con V13 rota) |
| Comparación con la línea base 1eab728 (`comparacion_linea_base.txt`) | 18 de 21 ficheros idénticos. Las 3 diferencias son pruebas **nuevas**, todas en PASS (ver abajo) |
| INT-V13-perm | 78 PASS |
| Controles negativos de INT-V13-perm | 6/6 detectados |
| `pocg.v038_stage3` (5 repeticiones, carrera × 500) | Matriz de mutaciones 48/48; R-B7-UNGUARDED 7/7; control DR7-1 PASS |
| `tools/xaudit_dynamic.py` (3000 operaciones) | 10 PASS, 1 INFO (coste de la guardia); D1b sin rutas sin receta |

### Diferencias frente a la línea base (todas son pruebas añadidas)

| Etapa | Base → ahora | Qué se añadió |
|---|---|---|
| coverage | 110 → 111 PASS | COV-audit de C8 prueba también la omisión de su nuevo R2 C (DA-1) |
| integrity | 540 → 720 PASS | 18 casos nuevos de las matrices del diseño: B7-1, B7-4, B7-16, B7-17b, B7-20 (×3), B7-21, B7-23, B7-24, C8-2, C8-3, C8-4, C8-5, M1 pending→ALREADY_MEMBER, DA-6, DA-7, suspended→active. Los de corrupción previa se preparan con inyección explícita (`pocg_inject`) |
| pscen | +20 det, +100 carrera, +15 mutación | **R-C8-B7** (A: C8 `INVALID_STATE_TRANSITION`, B7 espera en R2; B: B7 activa, C8 espera y aprueba). **MUT-C8-R2** detectada 10/10. **MUT-V13-C8P** detectada 5/5 en A y 0/5 en B: en B no es observable (el perfil ya está activo), como dice el diseño (§22.1) |

### Matriz de mutaciones (4 configuraciones × 4 mutaciones; sin mutación, los mismos casos pasan en las 4)

| Mutación | guardia + T-V13 | sin guardia + T-V13 | guardia sin T-V13 | sin guardia ni T-V13 |
|---|---|---|---|---|
| MUT-B7-NOGLOBAL | resultado/categoría | resultado/categoría | resultado/categoría | resultado/categoría |
| MUT-V13-B7 | 23514 | 23514 | PX001 (G-V13c) | invariante V13 + estado final |
| MUT-V13-C8P | 23514 | 23514 | PX001 (G-V13c) | invariante V13 + estado final |
| MUT-V14-C8 | invariante V14 + estado final | ídem | ídem | ídem |

### R-B7-UNGUARDED (escritor del rol de operaciones sin guardia frente a B7)

| Configuración | A (B7 en HOLD) | A′ (B7 escribió, sin confirmar) | B (B7 confirmado) | Carrera × 500 |
|---|---|---|---|---|
| T-V13 instalado | W 23514 sin esperar; V13 limpia | W 23514 (rechazo conservador) | W permitida (legítima) | W permitida 22, W 23514 478; V13 limpia siempre; orden de commit coherente |
| MUT-V13-PERM-OFF | W confirma la violación → la auditoría tras W la ve; B7 la detecta (`INTERNAL`) y no repara | Violación transitoria entre el commit de W y el de B7, vista por la auditoría tras W | Sin violación | — |

## Cambios de pruebas antiguas (explicados contra el diseño)

| Prueba | Cambio | Motivo |
|---|---|---|
| Preparación de B7 en coverage, integrity, scenarios, xaudit | `make_pending_activation`: perfil **nuevo** `provisioned` + S1 `pending` | Antes se degradaba un perfil activo a `pending`, que T-V13-1 prohíbe (un perfil nunca vuelve a `provisioned`) |
| `mix.py:147-148` | Perfil `provisioned` + membresía `pending` (antes `pending` + `suspended`) | X1; requisito RI-7 |
| CON-37e | Perfil final `provisioned` | Renombre X1 |
| R-UN-B7 | Inscripción inicial `pending`; A: `PROMOTED` | DISENO_v038 §15. Con la inscripción `active`, S `pending` viola V14 y B7 responde `INTERNAL` |
| P-B7-M1s | M1 `target pending`; `CREATED` en los dos órdenes | §11.1: `target pending` admite perfil `provisioned` o `active`. Se sigue exigiendo la espera en R2 |
| P-M1-B5-suspended → P-M1-B5-pending; N-M1-suspended-active-profile → N-M1-target-suspended | `target pending`; `suspended` ya no es un destino válido (`VALIDATION_FAILED`) | §11.1 |
| C8 en la mezcla y en xaudit | `ENROLLMENT_INVALID` → `INVALID_STATE_TRANSITION` | R-2 (§10) |
| B7 en la mezcla y en xaudit | `ALREADY_ENROLLED` ya no es un resultado de B7 | Con S `pending`, una inscripción `active` viola V14: B7 responde `INTERNAL` (receta nueva) |

## Defectos del arnés encontrados durante la etapa (corregidos antes de 2cd7f05)

1. `pocg.v038_stage3` no activaba el mecanismo `advisory`: la guardia no veía los bloqueos (PX001 en operaciones legítimas).
2. La auditoría de R-B7-UNGUARDED contaba V13 en todo el esquema (incluía la corrupción de órdenes anteriores) y no auditaba
   justo después del COMMIT de W. Ahora se acota al perfil del escenario y se audita tras W y al final.

## Límites

- Perfil smoke (muestra reducida); no es la batería formal.
- PostgreSQL 16 local; no es Supabase.
