# Evidencia de la etapa 4b de v0.3.8 (códigos con `max_uses`, REVOKE_CODE, modos de C6 y contrato de respuesta)

- **Commit del código:** 9f1597b (rama `v038-impl`), árbol limpio en todas las ejecuciones de esta carpeta.
- **Instancia:** PostgreSQL 16.15 local. No es una validación de Supabase.
- **Alcance:**
  - `organizations.mode` (`invite_only`, `code_with_approval`, `code_auto`) y `class_join_codes.max_uses` (NULL = ilimitado), con `max_uses` inmutable en la guardia (DA-4);
  - V12 en el verificador (`use_count > max_uses`);
  - C6(profile, code) según DISENO_v038 §7: pasos 1–6 y 8, campos `membership_status`, `enrollment_status` y `membership_change` (DR5-1, H-1). El paso 7 (capacidad) es de la etapa 4c;
  - REVOKE_CODE (DA-5);
  - ORG_UPDATE con cambio de modo.

| Comprobación | Resultado |
|---|---|
| Batería smoke completa (17 etapas) | 20 criterios «sin fallos en la muestra»; V-V13: 17 etapas auditadas, ninguna con V13 rota. Perfil smoke: no es aprobación |
| Comparación con la etapa 4a (`comparacion_con_etapa4a.txt`) | 17 de 21 ficheros idénticos; las 4 diferencias son pruebas nuevas, todas PASS (o FAIL esperado en mutaciones) |
| integrity | 870 → 1880 PASS (188 casos × 10). Nuevos: matriz C6 (G1–G6, I1–I6, A1–A14, U1–U14, N1, N2 y variantes «agotado»); 16 reintentos; reintento con revocación, vencimiento y agotado+vencido; fronteras `expires_at = t` (invitación y código) y `t + 1 µs`; REVOKE_CODE; ORG_UPDATE con modo |
| vscen | 10 escenarios nuevos (T-USE-1/2/3, T-REV-C6, T-MODE-4, T-ORG-C6, R-C6-AUTO-C8, R-C6-C8, R-C6-M1, T-ACT-C6). Órdenes A/B: 200/200 PASS con la espera en el paso esperado. Carrera: 1000/1000. Las 5 mutaciones nuevas, detectadas 10/10 cada una |
| temporal | T-INV-1 nuevo (la invitación vence durante la espera de B7): 10/10 |
| coverage | 117 → 125 PASS (omisiones de bloqueo de C6 y REVOKE_CODE) |
| `pocg.v038_stage4b` (nuevo; `stage4b_controls*.json*`) | 7 mutaciones de C6 a nivel de casos × 2 configuraciones (guardia sí/no) × 5 repeticiones: 96/96 celdas correctas → APROBADO |
| INT-V13-perm / controles | 78 PASS / 6 de 6 |
| `pocg.v038_stage3` | APROBADO (sin regresión de la etapa 3) |
| `tools/xaudit_dynamic.py` | 10 PASS, 1 INFO. D1b: 84 rutas enumeradas, todas con receta y auditadas |

## Cambios en el arnés (no en el producto)

- `det._view` ahora pasa al post de cada escenario los campos de respuesta (`reason`, `membership_status`, `enrollment_status`, `membership_change`). Es un cambio aditivo: los demás escenarios no los usan.
- Los recursos de C6 en `coverage.SPEC` se derivan del código y del actor (`c6_org`, `c6_klass`, `c6_profile`, `c6_slot`, `c6_members`, `c6_pair`), igual que la propia operación. Antes exigían `org`, `klass` y `profile` como parámetros, y xaudit fallaba con `KeyError: 'org'` en las llamadas de la mezcla.
- xaudit declara como imposible la ruta `C6|CREATED`: el literal viene de `ensure_enrollment` y C6 lo traduce a `OK`.

## Limitaciones de esta etapa (dichas claramente)

1. **Capacidad:** las filas A15, A16, U15, U16, N4 y el reintento «capfull» quedan para la etapa 4c (R1², `max_students`).
2. **No escritos:** T-ACT-B3 y P-B7-C6, que estaban en la lista tentativa. El reintento «lastuse» solo se probó en A1 y U1, no en las 16 parejas.
3. **Dos mutaciones se detectan solo por el paso de espera, no por el resultado:** MUT-C6-R2 (T-ACT-C6) y MUT-C6-R3 (R-C6-AUTO-C8). En esos escenarios otro bloqueo que la operación también toma (R3 y R7) sigue serializando, así que el resultado final no cambia. La omisión se ve porque la espera aparece en otro paso, y la etapa coverage la detecta además por la auditoría de `pg_locks`.
4. **Observación para decidir más adelante:** la guardia no impide escrituras que violen V14 (pareja membresía/inscripción). Con MUT-C6-APPROVAL-ACTIVE, la guardia activa dejó pasar una inscripción `active` con la membresía `pending`. La detectaron el verificador (V14) y las comprobaciones del caso. Así está diseñado hoy: V14 vive en el verificador, no en un disparador permanente como V13.
