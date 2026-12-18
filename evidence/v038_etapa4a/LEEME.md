# Evidencia de la etapa 4a de v0.3.8 (invitaciones con vencimiento y revocación; organización activa)

- **Commit del código:** 4cb51de (rama `v038-impl`), árbol limpio.
- **Alcance:**
  - `invitations.expires_at NOT NULL` y estado `revoked` (DA-2);
  - REVOKE_INV (auxiliar, B2);
  - B7 con R1 C de la organización de S y `ORG_UNAVAILABLE` (DA-3);
  - B3 según §11.2 (vencida, revocada, organización suspendida, clase no activa sin consumir la invitación);
  - ORG_UPDATE (auxiliar) y regla de guardia `organizations` UPDATE → R1 X;
  - el vencimiento de la invitación no lo cambia ninguna operación (guardia).

| Comprobación | Resultado |
|---|---|
| Batería completa smoke (17 etapas, incluida la nueva `vscen`) | 20 criterios «sin fallos en la muestra», incluidos V-38 (nuevo) y V-V13 (17 etapas auditadas) |
| Comparación con la etapa 3 (`comparacion_con_etapa3.txt`) | 18 de 21 ficheros idénticos; las 3 diferencias son pruebas nuevas, todas PASS |
| integrity | 720 → 870 PASS: 15 casos nuevos (B7-5, 6, 8, 9, 10, 11, 12, 13; B3 vencida, revocada, organización, clase; REVOKE_INV; REVOKE_INV de aceptada/inexistente; ORG_UPDATE) |
| vscen (nueva) | T-REV-B7, T-REV-B3, T-ORG-B7: órdenes A/B 60/60 PASS con la espera esperada (R6 o R1), carrera 300/300; mutaciones MUT-REV-B7-R6, MUT-REV-B3-R6 y MUT-ORG-B7 detectadas 10/10 cada una |
| coverage (tipo `coverage`) | 111 → 117 PASS: auditorías de REVOKE_INV, ORG_UPDATE y del R1 C nuevo de B7 |
| INT-V13-perm / controles | 78 PASS / 6 de 6 |
| `pocg.v038_stage3` | APROBADO (sin regresión de la etapa 3) |
| `tools/xaudit_dynamic.py` | 10 PASS, 1 INFO; rutas nuevas con receta (B3/B7 ORG_UNAVAILABLE, REVOKE_INV, ORG_UPDATE) |

## Pendiente (para la etapa 4b, junto con los códigos)

- El **vencimiento durante la espera** de la invitación (análogo a T-C6-1 de la etapa `temporal`). El instante efectivo se toma
  después del último bloqueo, como en T-2, pero esta prueba temporal todavía no está escrita.
- La frontera exacta `expires_at = t`: el código usa `expires_at > t` (vencida si `<=`); no hay caso con reloj fijo todavía.
