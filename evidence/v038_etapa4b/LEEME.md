# Evidencia de la etapa 4b de v0.3.8 (códigos con `max_uses`, REVOKE_CODE, modos de C6 y contrato de respuesta)

- **Commit del código:** a8c7610 (rama `v038-impl`). Es el cierre de la 4b; la primera versión fue 9f1597b.
- **Árbol limpio:** en todas las ejecuciones de esta carpeta, salvo una: durante la batería smoke se editó
  `docs/DECISIONES_v038.md` (solo documentación, ningún fichero de código). El resto se ejecutó después de su commit.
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
| integrity | 870 → 2020 PASS (202 casos × 10). Nuevos: matriz C6 (G1–G6, I1–I6, A1–A14, U1–U14, N1, N2 y variantes «agotado»); 32 reintentos (las 16 parejas, cada una también con el último uso del código); reintento con revocación, vencimiento y agotado+vencido; fronteras `expires_at = t` (invitación y código) y `t + 1 µs`; REVOKE_CODE; ORG_UPDATE con modo |
| vscen | 12 escenarios nuevos (T-USE-1/2/3, T-REV-C6, T-MODE-4, T-ORG-C6, R-C6-AUTO-C8, R-C6-C8, R-C6-M1, T-ACT-C6, P-B7-C6, T-ACT-B3). Órdenes A/B: 240/240 PASS con la espera en el paso esperado. Carrera: 1200/1200. Las 6 mutaciones nuevas, detectadas en todas las repeticiones |
| temporal | T-INV-1 nuevo (la invitación vence durante la espera de B7): 10/10 |
| coverage | 117 → 125 PASS (omisiones de bloqueo de C6 y REVOKE_CODE) |
| `pocg.v038_stage4b` (nuevo; `stage4b_controls*.json*`) | Parte 1: 7 mutaciones de C6 a nivel de casos × 2 configuraciones (guardia sí/no) × 5 repeticiones. Parte 2: omisiones de bloqueo **sin guardia**, exigiendo un resultado o estado final incorrecto (no basta con que la espera salga en otro paso): 8 parejas requeridas, con daño en 5 de 5 repeticiones cada una, y 2 parejas informativas. Total: 116/116 celdas correctas → APROBADO |
| INT-V13-perm / controles | 78 PASS / 6 de 6 |
| `pocg.v038_stage3` | APROBADO (sin regresión de la etapa 3) |
| `tools/xaudit_dynamic.py` | 10 PASS, 1 INFO. D1b: 84 rutas enumeradas, todas con receta y auditadas |

## Cambios en el arnés (no en el producto)

- `det._view` ahora pasa al post de cada escenario los campos de respuesta (`reason`, `membership_status`, `enrollment_status`, `membership_change`). Es un cambio aditivo: los demás escenarios no los usan.
- Los recursos de C6 en `coverage.SPEC` se derivan del código y del actor (`c6_org`, `c6_klass`, `c6_profile`, `c6_slot`, `c6_members`, `c6_pair`), igual que la propia operación. Antes exigían `org`, `klass` y `profile` como parámetros, y xaudit fallaba con `KeyError: 'org'` en las llamadas de la mezcla.
- xaudit declara como imposible la ruta `C6|CREATED`: el literal viene de `ensure_enrollment` y C6 lo traduce a `OK`.

## Limitaciones de esta etapa (actualizadas en el cierre)

1. **Capacidad:** pasa a la 4c, con el modelo nuevo **por clase con paquetes de plazas** (ver `docs/DECISIONES_v038.md`, decisión
   del 2026-12-18). Las filas A15, A16, U15, U16, N4 y el reintento «capfull» se escribirán con ese modelo.
2. **Cerrado en a8c7610:** T-ACT-B3 y P-B7-C6 están escritos (con la mutación MUT-B3-R3), y el reintento «lastuse» cubre las
   16 parejas.
3. **Cerrado en a8c7610:** cada omisión de bloqueo de C6 y de B3 tiene ahora al menos un escenario donde, sin guardia, produce
   un resultado o estado final incorrecto (parte 2 de `pocg.v038_stage4b`). Hay dos casos que se documentan como inocuos, y son
   así por diseño:
   - quitar R3 en R-C6-AUTO-C8 no hace daño, porque R7 serializa el mismo par;
   - quitar R2 en T-ACT-C6 no hace daño, porque R3 serializa (el alumno es de la misma organización).
   Las mismas omisiones sí hacen daño en R-C6-C8 y en P-B7-C6.
4. **Pendiente de decisión (sin cambios):** la guardia no impide escrituras que violen V14. Hoy V14 la detecta el
   verificador, no un disparador permanente como V13.
