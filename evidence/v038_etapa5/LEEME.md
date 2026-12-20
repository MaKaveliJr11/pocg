# Evidencia de la etapa 5 de v0.3.8: batería formal completa (perfil `full`, 2 pasadas)

- **Código probado:** 5d7dd30 (rama `v038-impl`), árbol limpio en todas las etapas de las dos pasadas.
- **Instancia:** PostgreSQL 16.15 **local** (puerto 54329), mecanismo `advisory`.
- **Alcance:** es una aprobación en esta instancia local. **No valida Supabase.**
- **Resultado consolidado** (`CONSOLIDADO.md`, generado por `python -m pocg report`):
  **APROBADA en PostgreSQL local (2 pasadas con semillas distintas; no valida Supabase).**

| Pasada | Semilla | Duración (suma de etapas) | Criterios |
|---|---|---|---|
| 1 | 1001 | 3,24 h | 20 de 20 APROBADO (local) |
| 2 | 2002 | 3,49 h | 20 de 20 APROBADO (local) |

## Cifras principales (cada pasada)

- **Orden forzado:**
  - C9-2: bloqueo esperado observado en 4400/4400 iteraciones deterministas de la tabla C.6;
  - el resto de escenarios (V-K, V-R, V-P, V-38): 200 iteraciones por orden.
- **Carrera libre:** 10 000 iteraciones por escenario.
- **C9-1 y C9-3:** 0 iteraciones con violación de invariantes; 0 interbloqueos (40P01) en la ejecución normal.
- **V-I:** 339 casos secuenciales × 200, todos PASS.
- **Mezcla (2 × 30 min):** entre 720 000 y 840 000 operaciones por ejecución. Al final, las invariantes V1–V14 (V10 y V11
  incluidas) quedaron a 0 en las cuatro ejecuciones.
- **Inanición (C9-7):** 1000/1000 intentos por celda (E8a y C3 con W = 8, 32 y 128), el 100 % bajo T_max.

Los detalles por criterio están en `pass1_VERDICT.md` y `pass2_VERDICT.md`. Los registros crudos están en
`results/v038/full_pass{1,2}/`, que no está en git por tamaño. Sus `SHA256SUMS` están copiados aquí, y la suma de esos ficheros
en `sha256_de_los_SHA256SUMS.txt`.

## Incidencias durante la ejecución (dichas claramente)

1. **El primer arranque falló porque la base de datos estaba detenida.** Era un error del arnés, no una prueba fallida. Se
   arrancó la base de datos y se borró esa carpeta antes de empezar de nuevo.
2. **El entorno en la nube se reinició durante la etapa `integrity` de la pasada 1.**
   - Las etapas ya terminadas estaban guardadas y se conservaron (mismo commit, árbol limpio).
   - El registro parcial de `integrity` se apartó a `results/v038/_parciales/` para no duplicar filas (el fichero se abre en
     modo de añadir), y la etapa se repitió entera.
3. **Por el límite de 2 horas por proceso, cada pasada se ejecutó en 2–3 tramos** sobre la misma carpeta. El arnés reutiliza
   las etapas ya terminadas de esa carpeta y registra su procedencia. Todas las etapas de las dos pasadas son de 5d7dd30 con
   árbol limpio (tabla «Procedencia» de cada `VERDICT.md`).

## Lo que esta aprobación NO cubre

- **Supabase:** el *pooler*, RLS, Auth, Edge Functions, la latencia de red y los planes reales.
- **Lo declarado como no modelado en las etapas 4a–4d:**
  - el límite por cuenta u organización;
  - precios y cobro;
  - el vencimiento de un paquete durante una espera;
  - las limitaciones de cada `LEEME.md`.
