# Defecto del arnés A-1: la mezcla hereda las corrupciones de INT-19 (bloques E/F, `rows`)

**Estado:** defecto del arnés **confirmado** con la evidencia de `results/v035/rows_pass1`. **No está corregido** en el commit
de la batería (dfd6c3e). El parche y la regresión se proponen aparte.

## Qué se observó

`results/v035/rows_pass1/VERDICT.md` marca **Mezcla: RECHAZADO**. La mezcla run0 (semilla 1001) informa
`V = {V1: 2, V2: 2, V3: 1, V4: 1, V6: 0}` **desde el primer tick (t = 10 s) y sin cambios** durante 30 min.
Hay una excepción: V3 pasa a 0 en t ≈ 610 s. La run1 empieza con V todo en 0.

## Causa

1. `pocg/stages.py::STAGES` fija el orden de ejecución: `… int19, race, mix, starvation, cost`. El orden de `--stages`
   no lo cambia.
2. `stage_int19` / `int19.run` crean las corrupciones intencionadas a-e y el caso INT-19-O1-frontera, y **no truncan**.
3. `stage_mix` trunca **después** de cada ejecución, **no antes** de la primera.
4. En v0.3.4 (`results/full_pass1`) y en los bloques A/C de advisory, `race` se ejecutaba entre `int19` y `mix` y truncaba.
   En los bloques E/F, `race` se **reutiliza** (`--reuse-stages race`), así que no se ejecuta, y `mix` arranca sobre los
   datos de INT-19.
5. En los bloques B/D de advisory, `mix` se ejecuta en una invocación aparte, con un esquema nuevo. Sus primeros ticks son
   todos 0 en las cuatro ejecuciones, así que **no están afectadas**.

## Las cuentas cuadran con INT-19

| Corrupción de INT-19 | Detector | Aporte |
|---|---|---|
| a (anonimizado + matrícula activa) | V1 | 1 |
| b (anonimizado + matrícula pendiente) | V1 | 1 |
| c (titular anonimizado) | V2 | 2 (el mismo recuento que da el registro de corruption-c) |
| d (anonimizado + turno `reserved` vigente) | V3 | 1; el turno vence a los 10 min y J-expire lo cierra → V3 = 0 en t ≈ 610 s |
| e (anonymized_at sin status `removed`) | V4 | 1 |
| O1-frontera, S2 (vence 1 µs después) | V3 | J-expire lo cierra en su primera pasada; no aparece en t = 10 s |

## Clasificación

Son datos sembrados por otra etapa, **no** producidos por las operaciones de la mezcla. Según la regla del proyecto
("los errores del propio arnés deben clasificarse como inconclusos"), la run0 de la mezcla de `rows` en E/F es
**ARNÉS INVÁLIDO**: no cuenta ni como aprobación ni como violación real de invariantes. El veredicto automático
(RECHAZADO) se conserva tal cual en el artefacto; esta reclasificación se declara aquí y en el informe.

La run1 de `rows` pasada 1 sí arrancó limpia: V = 0 durante toda la ejecución. Falló por el mismo motivo que advisory
(`j_backlog_after_final_run = 3`).

Impacto en las conclusiones: ninguno sobre la elección de mecanismo. `rows` ya está RECHAZADO por C9-7.

## Parche propuesto (no aplicado)

- `stage_mix`: `run_.truncate()` **antes** de cada ejecución, además de después.
- Comprobación de precondición en `run_mix`: si `verify.run_v(monitor, org=None)` no está limpio antes de lanzar los
  workers, la ejecución es `INCONCLUSIVE` ("estado inicial contaminado").
- `stage_int19`: truncar al terminar.
- Regresión: una ejecución corta con `--stages int19 mix` y `race` reutilizada debe dar V = 0 en el tick inicial; y la
  repetición de la mezcla de `rows` en un commit nuevo.
