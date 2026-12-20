# Evidencia de la etapa 4d de v0.3.8 (contratos de F1, C7, C1, C3, C4, ARCHIVE, TURN_END; X6; V10)

- **Commit del código:** 19f0677 (rama `v038-impl`), árbol limpio en todas las ejecuciones.
- **Instancia:** PostgreSQL 16.15 local. No es una validación de Supabase. Perfil smoke: no es una aprobación de PoC-G.
- **Contratos:**
  - aprobados en la revisión 7: §11.2 (X4, H24, H25, H26, X5) y §14 (fila corregida de CON-38, X6; CON-38p/q);
  - los detalles que la revisión 7 no fijaba están en la «Adenda 4d» de `docs/ENMIENDA_v038_4c.md`;
  - incluye el bloqueo de mensajes por cupo excedido, que Ignacio pidió el 2026-12-18.

## Resultados

| Comprobación | Resultado |
|---|---|
| Batería smoke completa (17 etapas) | 20 criterios «sin fallos en la muestra». Las 13 mutaciones de vscen, detectadas |
| Comparación con la 4c (`comparacion_con_etapa4c.txt`) | 16 de 21 ficheros iguales en (tipo, estado). Las 5 diferencias son pruebas nuevas: INT-19-V10, integridad, vscen. Ninguna prueba que ya existía cambió de estado. CON-38 cambió de resultado esperado (X6) y pasa en sus dos órdenes |
| integrity | 339 casos × 10, todos PASS. Nuevos (42): F1 (orden de X4, X6, 7 casos de cupo excedido: por encima, justo en el límite, el pendiente cuenta, se recupera comprando o cancelando, el paquete vence en la frontera, sin límite configurado), H24 (4), H25 (4), H26 (C4: 3; C3 y ARCHIVE: 6 cada uno), X5 (3) |
| vscen | 4 escenarios nuevos (CON-38p, CON-38q, T-C4-ARCH, T-C3-ARCH): 80 órdenes forzados y 400 carreras, todo PASS. MUT-38P-R3, MUT-38Q-R4 y MUT-H26-R4, detectadas |
| INT-19 | INT-19-V10-sanity nuevo: 0 hallazgos con datos válidos; las 2 corrupciones (titular de otra organización, titular con rol de estudiante) se detectan acotadas y globales |
| inanición (C9-7) | PASS en las 6 celdas (ver «Errores») |
| `pocg.v038_stage4d` (nuevo) | 62/62 → APROBADO. 10 mutaciones de lógica (H24, H25 en C1 y en C4, H26 OK vacío, H26 I sin escritura, H26 I con escritura, X4, X6, cupo de F1, X5) × guardia sí/no × 5. Sin guardia: MUT-38Q-R4 y MUT-H26-R4 en T-C4/C3-ARCH causan un resultado incorrecto en 5 de 5 repeticiones |
| INT-V13-perm / controles / INT-V14-perm | 78 PASS / APROBADO / 57 PASS (APROBADO) |
| `pocg.v038_stage3` / `stage4b` / `stage4c` | APROBADO / APROBADO / APROBADO |
| xaudit dinámico | 10 PASS, 1 INFO. D1 (rutas de la mezcla), D1b (todas las rutas del código) y D6 (escrituras): sin discrepancias |
| xaudit estático | Dos avisos de «mismo conjunto, distinto orden» que son artefactos del análisis. C6 y F1 tienen cada uno dos llamadas a un mismo paso en ramas distintas (C6: código inexistente; F1: rechazo y éxito toman R8 X en sitios distintos). El dinámico confirma que las dos rutas coinciden con la matriz |

## Errores encontrados y corregidos durante la etapa

1. **Al reescribir F1 borré sin querer cuatro clases de `ops.py`** (M1, REVOKE_INV, REVOKE_CODE, ORG_UPDATE). Lo detectó el
   import antes de ejecutar nada. Las restauré desde el commit anterior y comprobé con `git diff` que no quedaba ninguna otra
   eliminación.
2. **Los rechazos de F1 no tomaban R8 X** de la conversación existente. La auditoría D1 de la mezcla lo detectó (382
   discrepancias). Ahora toman la ruta completa de la matriz sin escribir, y la excepción «salida temprana» de F1 en xaudit
   desaparece.
3. **Inanición, celda STARV-C3** (la batería quedó RECHAZADA en la primera pasada). La sonda F1 recibía:
   - `ASSIGNMENT_UNAVAILABLE` con la clase objetivo todavía archivada, que es el contrato X6 (§14 lo anticipa);
   - `ENTITLEMENT_LIMIT`, porque las clases de la prueba tenían W alumnos con el límite por defecto de 25.
   Se corrigió el arnés: la sonda admite `ASSIGNMENT_UNAVAILABLE` en esa celda, y las clases de la prueba tienen
   `seat_base = W`. Los tiempos ya cumplían en la pasada rechazada (100 % bajo T_max).
4. **Recetas de xaudit y pruebas de comportamiento** (J-3a, J-4): se actualizaron al contrato nuevo de TURN_END (adiós a
   `NOT_RESERVED`).

## Limitaciones (dichas claramente)

1. **MUT-38P-R3 (E8a sin R3 frente a UNENROLL) no hace daño en CON-38p:** R7 X de la inscripción sigue serializando. Se
   detecta solo por el paso de espera. La omisión de R3 en E8a hace daño en CON-37a..e (mutación `E8a_sin_R3`).
2. **V5 comprueba al final la relación de un `DEFERRED`.** En CON-38p/q, orden B, la segunda operación la retira después y
   legítimamente, así que en esas dos celdas se omite solo ese mensaje. El post del escenario comprueba el resto.
3. **El bloqueo por cupo excedido de F1 no toma la clave de capacidad.** Es a propósito, para no serializar los mensajes de
   una clase: lee el recuento y el límite en una sentencia. No hay escenario de orden forzado contra ADD_SEATS o CANCEL_SEATS;
   el comportamiento está en los casos de integridad. Es una regla de negocio, no una invariante.
4. **CON-38 ya no ejercita P2** (el turno en vuelo), porque F1 no escribe con la clase archivada. P2 se ejercita en CON-38p/q.
