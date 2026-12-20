# Evidencia de la etapa 4c de v0.3.8 (R-1, candado de V14, capacidad por clase con paquetes, CANCEL_PENDING, B5)

- **Commit del código:** 9d21a81 (rama `v038-impl`).
- **Árbol limpio:** en todas las ejecuciones, salvo el análisis estático. Después de la batería se clasificaron en
  `tools/xaudit_static.py` las escrituras de los módulos de prueba; es un cambio solo de la herramienta, que va en el commit
  de esta evidencia.
- **Instancia:** PostgreSQL 16.15 local. No es una validación de Supabase. Perfil smoke: no es una aprobación de PoC-G.
- **Diseño:** `docs/ENMIENDA_v038_4c.md`. Es una enmienda a la revisión 7, nacida de la decisión de producto de Ignacio del
  2026-12-18: límite **por clase** con paquetes de plazas, un pendiente ocupa plaza, el profesor puede cancelar pendientes y,
  por encima del límite, nadie sale de la clase.

## Resultados

| Comprobación | Resultado |
|---|---|
| Batería smoke completa (17 etapas) | 20 criterios «sin fallos en la muestra». Las 10 mutaciones de vscen, detectadas |
| Comparación con el cierre de la 4b (`comparacion_con_etapa4b.txt`) | 18 de 21 ficheros iguales en (tipo, estado). Las 3 diferencias son pruebas nuevas: coverage 125 → 150, integrity 2020 → 2970, vscen. Ninguna prueba que ya existía cambió de estado |
| integrity | 297 casos × 10, todos PASS. Nuevos: R-1 (5), capacidad de C6 (16 filas T × lleno/sin límite/última plaza; 8 filas idempotentes × lleno/sin límite, que es la N4 nueva), un pendiente ocupa plaza, paquetes (activo, cancelado, frontera `expires_at = t` y `t + 1 µs`, ADD_SEATS abre plaza, por encima del límite), C7/B3/B7/M1/C8 con la clase llena, CANCEL_PENDING (6), B5 (3) |
| vscen | 6 escenarios nuevos (T-CAP-1..4, T-PACK-1/2): 120 órdenes forzados y 600 carreras, todo PASS. MUT-CAP-R4K detectada en los 6 |
| mix | 2 ejecuciones PASS con clases de 5–25 plazas: miles de altas rechazadas por clase llena, compras, cancelaciones y vencimientos de paquetes, CANCEL_PENDING y B5. Invariantes, V11 incluida, limpias al final |
| INT-V14-perm (nuevo) | 57/57 PASS: 26 escrituras secuenciales con `pocg_app` y `pocg_fixture`, la inyección con réplica y 3 intercalaciones de dos sesiones sin guardia × 10. Controles: quitar T-V14-1, quitar T-V14-2 o quitar el `FOR SHARE` hace fallar los casos que les corresponden → APROBADO |
| `pocg.v038_stage4c` (nuevo) | 86/86 → APROBADO. Mutaciones de lógica de capacidad (6) × guardia sí/no × 5. La guardia rechaza cambiar `seat_base` y reactivar un paquete. **Sobreventa determinista:** sin R4^2 X, C7 no espera y la clase queda con 2 alumnos y límite 1; con R4^2 X, C7 espera y recibe ENTITLEMENT_LIMIT |
| INT-V13-perm / controles | 78 PASS / APROBADO |
| `pocg.v038_stage3` / `pocg.v038_stage4b` | APROBADO / APROBADO (114/114) |
| xaudit dinámico | 10 PASS, 1 INFO. D1b: todas las rutas del código (las de ENTITLEMENT_LIMIT incluidas) tienen receta y su auditoría de `pg_locks` coincide |
| xaudit estático | Sin discrepancias nuevas. Queda la de antes (la rama de C6 sin código válido toma solo R6) |

## Errores encontrados y corregidos durante la etapa

1. **El primer borrador de CANCEL_PENDING violaba V13.** Retiraba la membresía `pending` de un perfil `provisioned`. La
   guardia lo rechazó (PX001) en la primera ejecución. Ahora toma R2 C y solo retira la membresía si el perfil está `active`.
   La enmienda E4 lo recoge.
2. **CANCEL_PENDING con un id inexistente no bloqueaba nada.** El xaudit dinámico lo detectó. Ahora toma R7 X por parámetro,
   como las demás operaciones (K-1).
3. **Siete fixtures creaban corrupción de V14 con `pocg_fixture`.** El candado nuevo los rechaza al confirmar, y ahora se
   crean por inyección (`pocg_inject`, DR6-3b):
   - integridad: 6 filas de C6 y N-B7-21;
   - INT-19: corrupciones a y b;
   - 2 recetas de xaudit.
   Además, 3 recetas de M1 (REACTIVATED con inscripción viva) parten de `suspended` en vez de `removed`.
4. **Dos expectativas de control mal planteadas, corregidas tras comprobarlas:**
   - en INT-V14-perm, el caso C2 no depende de T-V14-2;
   - en la 4c, el caso «rejoin» no distingue la mutación de membresía huérfana.

## Limitaciones (dichas claramente)

1. **Enmascaramientos que cambian con R4^2 X.** Ahora dos C6 del mismo código ya se serializan por la clase:
   - MUT-USE (sin R6) ya no hace daño en T-USE-1/2. R6 sigue siendo necesario frente a REVOKE_CODE (T-REV-C6, detectado);
   - MUT-CAP-R4K no hace daño en T-CAP-1, porque R6 lo cubre;
   - MUT-R2 (sin R7) en R-RE-C7C7 se ve ahora solo por el paso de espera.
   El daño real sin cada bloqueo se demuestra en otros escenarios (T-REV-C6; T-CAP-2..4 y la sobreventa determinista).
2. **La carrera libre sin R4^2 X no mostró sobreventa en 900 iteraciones.** La ventana es de una sentencia. Por eso la prueba
   que cuenta es la determinista (punto de retención después de la comprobación).
3. **Las bajas no toman R4^2 X** (UNENROLL, E8a, CANCEL_PENDING). Es seguro: bajar el recuento nunca rompe el límite, y como
   mucho una alta concurrente ve la plaza ocupada un instante más, que es un resultado conservador. Por eso no hay escenario
   de orden forzado CANCEL_PENDING frente a C6; el caso secuencial está en integridad.
4. **No modelado en la 4c:**
   - el límite por cuenta u organización (pendiente de los planes);
   - el bloqueo de mensajes por encima del límite (es de F1, en la 4d);
   - el vencimiento de un paquete durante la espera (la frontera exacta sí se prueba);
   - precios y cobro.
5. **`seat_base` está congelado** por la guardia hasta que exista el plan (respuesta 3 pendiente).
