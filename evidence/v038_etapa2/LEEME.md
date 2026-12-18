# Evidencia de la etapa 2 de v0.3.8 (migración del arnés a roles separados)

- **Commit del código:** c34c593 (rama `v038-impl`). Todo se ejecutó con el árbol limpio.
- **Objetivo de la etapa:** que la batería v0.3.7 **no cambie de resultado** al pasar de un único rol propietario (`pocg_test`)
  a roles separados, y retirar `pocg_test`.

| Comprobación | Resultado |
|---|---|
| Línea base: batería v0.3.7 completa (16 etapas, perfil smoke) sobre 1eab728 (antes de migrar), en una copia aparte del árbol | 18 criterios «sin fallos en la muestra» |
| Batería v0.3.7 completa sobre c34c593 (migrado) | 18 criterios «sin fallos en la muestra»; los 21 ficheros de resultados con los **mismos** conteos (kind, status) que la línea base: `comparacion_linea_base.txt` |
| INT-V13-perm | 78 PASS, 0 PENDIENTE (`role-pocgtest-absent` ya pasa) |
| Controles negativos de INT-V13-perm | 6/6 mutantes detectados |
| `tools/xaudit_dynamic.py` (3000 operaciones, no 30000 como en v0.3.7) | Todos los apartados PASS (D2 coste: INFO), igual que la corrida histórica `results/v037/posterior/20261217-052024`. Fuera de esta carpeta: `results/` está en .gitignore |
| Conexión con `pocg_test` | Falla: el rol no existe |

## Defectos que encontró la comparación con la línea base (y se corrigieron antes de c34c593)

1. **Mezcla INCONCLUSA** (`permission denied for table help_turns`): la pasada final de J-expire usaba la conexión del monitor,
   ahora de solo lectura, y J-expire **escribe**. Ahora usa su propia conexión con `pocg_app`.
2. **TX-7 esperaba 5 s a ciegas:** leía el estado de otra sesión con el rol de fixtures, que sin `pg_monitor` ve
   `<insufficient privilege>`. Seguía en PASS, pero sin comprobar lo que dice comprobar. Ahora lee con el observador y **falla si
   no ve la sesión** (`observed_sleep_before_cancel`). La etapa `coverage` vuelve a 1,3 s, como en la línea base.

## Límites

- Perfil smoke (muestra reducida); no es la batería formal.
- PostgreSQL 16 local; no es Supabase.
- Los estados X1 y T-V13 todavía **no** están en el arnés: entran en la etapa 3, junto con las operaciones que los usan.
