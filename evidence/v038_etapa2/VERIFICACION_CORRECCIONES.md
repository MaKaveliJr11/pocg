# Verificación de las dos correcciones de la etapa 2 (2026-12-17)

Código: c34c593 (sin cambios; árbol limpio). Los mutantes se aplicaron **en memoria** (parche en el proceso), sin modificar ficheros.

## 1. Pasada final de J-expire de la mezcla (antes: INCONCLUSO por `permission denied for table help_turns`)

| Comprobación | Resultado |
|---|---|
| Causa: `j_expire_all_ref` con 3 turnos vencidos, con el rol observador | 42501 `permission denied for table help_turns` (el mismo error de la mezcla) |
| Corrección: lo mismo con el rol `pocg_app` | OK, 3 de 3 turnos vencidos; quedan 0 sin procesar |
| Mezcla, 3 corridas con semillas 3001–3003 (6 mezclas, 8 772 a 10 656 operaciones cada una) | 6/6 PASS, 0 errores, 0 inconclusos, 0 turnos pendientes que violen el criterio |
| Pasada final dentro de la mezcla | Procesó 0 turnos en las 6 mezclas porque el backlog al parar era 0; **igual que la línea base** (backlog 0, pasada 0). El caso con backlog lo cubren la reproducción de arriba y D5/D5b de `xaudit_dynamic` (PASS tras la migración) |
| Otras escrituras por conexiones de solo lectura | Revisión estática: el monitor de la mezcla, `a1-chk`, los monitores de starvation y el observador del Rig solo leen (más las cancelaciones previstas). Además, `pocg_observer` no tiene privilegios de escritura: cualquier escritura fallaría y se vería; la batería completa salió idéntica a la línea base |

## 2. TX-7 (antes: esperaba 5 s a ciegas y seguía en PASS)

| Comprobación | Resultado |
|---|---|
| Causa: otra sesión ejecuta pg_sleep; `pocg_fixture` lee pg_stat_activity | `state = NULL`, `query = '<insufficient privilege>'`; el observador ve `active` y la consulta |
| ¿TX-6 estaba ciega también? (lee `pg_locks` con `pocg_fixture`) | No: `pg_locks` muestra los bloqueos de otros roles a `pocg_fixture` |
| Corrección: coverage 5 veces, semillas 4001–4005 | 5 × 170/170 PASS; 1,2–1,5 s (línea base 1,3 s); TX-7 vio la sesión las 5 veces; cancelación 57014 |
| Mutante exacto del error original (solo la lectura de estado con `pocg_fixture`; la cancelación con el observador) | **TX-7 = FAIL** «no se observo la sesion ejecutando pg_sleep antes de cancelar»; las otras 169 PASS; 6,4 s (el síntoma original) |
| Primer intento de mutante (observador entero con `pocg_fixture`) | TX-7 INCONCLUSO por 42501 al cancelar: el mutante estaba mal planteado (cambiaba también quién cancela). Se rehizo como el mutante exacto de la fila anterior |

## Conclusión

Las dos correcciones resuelven la causa demostrada, son estables en repeticiones, y el error 2 ya no puede volver sin que TX-7 falle.
