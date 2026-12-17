# Riesgos que esta prueba local NO cubre

1. **Supabase no se ha probado.** Todo corre en PostgreSQL 16.15 local, con fsync/synchronous_commit desactivados (acelera, no cambia la semantica de bloqueos). La fase 2 (conexion directa y pooler en modo transaccion, roles sin superusuario, version y parametros reales) sigue sin hacerse.
2. **Operaciones simplificadas.** Una funcion real puede omitir un bloqueo R3/R4 que aqui si esta; lo cubre la revision estatica del inventario (accion 5 de D) y repetir PoC-G con las funciones reales.
3. **Sin RLS, SECURITY DEFINER ni privilegios** (rol de prueba con todos los privilegios): PoC-D.
4. **Sin presupuesto (R12), proveedor ni orquestador/Δ**: PoC-F y pruebas del orquestador.
5. **Volumen**: tablas pequenas, sin autovacuum relevante ni multixact masivos. La inanicion de E8a esta ligada a multixacts de filas con muchos bloqueadores compartidos: en produccion puede ser peor o mejor.
6. **Generador de carga**: pgbench en una maquina de 2 CPU que tambien aloja PostgreSQL y el arnes; la carga y el servidor compiten por CPU. Esto afecta a la intensidad real de la contencion y a los tiempos absolutos.
7. **Escenarios que ajustan C.4** (D-1 y D-3, aprobadas en v0.3.5): ver `DESVIACIONES.md`. O-1 resuelto; queda [PENDIENTE] si el cierre de un turno vencido aun `reserved` debe rechazarse y si el presupuesto (R12) lo ignora (PoC-F).
8. **Una aprobacion acota, no demuestra** (C.10): con 200 repeticiones por combinacion deterministas se detectan defectos con p >= 1,5 % con 95 % de probabilidad, y con 10.000 en carrera libre p >= 0,03 %.
9. **T_max = 5 s** es un valor provisional [PENDIENTE]; el resultado de inanicion depende de el.
10. **El arnes es Python con hilos** para las sesiones del par T1/T2 y la mezcla; para la inanicion la carga viene de pgbench. El tiempo medido por intento incluye la latencia de Python (milisegundos).
11. **Mecanismos alternativos implementados en SQL de prueba** (`--lock-mech`): las funciones `pocg_akey`/`pocg_alock` y la compuerta sobre la fila de `organizations` son modelos de prueba. Una implementacion de produccion debe repetir PoC-G con sus funciones reales, y en Supabase (pooler en modo transaccion: los bloqueos de aviso de transaccion son compatibles; los de sesion no).
12. **Colisiones de clave de aviso**: 32 bits por espacio de nombres (rango R1..R9; R6 lo comparten `invitations` y `class_join_codes`). Una colision solo produce contencion falsa (dos recursos comparten cola), no perdida de exclusion; el orden por clave evita interbloqueos por colision. Probabilidad aproximada de que dos recursos de la misma tabla compartan clave: n²/2³³ (con 100.000 filas, ~1).
13. **Latencia del chat con bloqueos equitativos**: con `advisory`, un E8a/C3 en cola hace esperar a las F1 que llegan despues (cola FIFO). La espera de F1 queda acotada por la duracion de las transacciones en curso, pero existe; se mide con la sonda F1 de `starvation.jsonl`. El umbral aceptable de latencia de F1 esta [PENDIENTE].
14. **Bloqueos de aviso y bloques EXCEPTION**: un bloqueo tomado dentro de una subtransaccion que se deshace se libera (TX-5). Las funciones reales deben tomar sus bloqueos fuera de bloques `EXCEPTION`; lo debe comprobar la revision estatica.
15. **La guardia de escritura es una herramienta de prueba**: no se propone como mecanismo de produccion (consulta `pg_locks` en cada fila escrita). Las sesiones medidas de inanicion corren sin ella.
16. **Escrituras fuera de las operaciones auditadas** (SQL manual, migraciones, futuras funciones) no toman los bloqueos de aviso; solo la revision estatica y la disciplina de despliegue lo evitan.
17. **Instante obsoleto en comprobaciones temporales (T-1, T-2, T-3)**: E8a (P2), C6 (caducidad de codigo) y F1 (`expires_at`) usan `now()` = inicio de la transaccion, anterior a las esperas de bloqueo. Reproducido en D3-a y D3-d. Parche propuesto en `patches/0001-…`; [PENDIENTE] de aplicar y de pasar la regresion.
18. **Comprobacion de pendientes de J-expire en la mezcla (A-2)**: cuenta con un instante posterior al de la pasada de J; da falsos pendientes (D5/D5b). Mientras no se corrija, un fallo `j_expire:quedan N` no distingue entre un defecto de J y un artefacto de la comprobacion.
19. **Aislamiento entre etapas del arnes (A-1)**: la mezcla no trunca antes de empezar; si la precede INT-19 sin una etapa intermedia que limpie, hereda sus corrupciones. Solo afecto a `rows` en v0.3.5.
20. **Adquisicion por id derivada de una lectura (K-1)**: `pocg_alock` calcula las claves a partir de las filas existentes; para un id inexistente no bloquea nada. Las funciones reales deben bloquear por el parametro, no por el resultado de una lectura previa.
21. **Alta de membresia fuera de la matriz (K-2)**: escribe `memberships` sin bloqueos de aviso y no esta en el inventario C.5.
22. **Configuracion de la instancia de prueba**: `fsync`, `synchronous_commit` y `full_page_writes` desactivados; los tiempos no son de produccion y no se prueba la durabilidad.

## Estado en v0.3.6 (commit a7daefa; batería en `results/v036`, informe en `docs/INFORME_v036.md`)

- 12: sustituido. Las claves son de 64 bits, `((rango<<3)|sub)<<56 | hash56`; R6 ya no se comparte (sub 1 invitaciones,
  sub 2 códigos). Colisiones probadas con el hash truncado (V-ADV-3).
- 14: sigue vigente para las funciones reales. El arnés no toma bloqueos dentro de EXCEPTION ni de SAVEPOINT (escaneo
  estático en la etapa `coverage`).
- 15 y 16: siguen vigentes. Guardia default-deny; límites en `AUDITORIA_COBERTURA_v036.md` §2.
- 17: resuelto en local (`pocg_clock()` después del último bloqueo; V-T aprobado en las 2 pasadas).
- 18: resuelto (criterio A-2 por `t_ref`; D5/D5b).
- 19: resuelto (A-1; V-A1 aprobado en las 2 pasadas).
- 20: resuelto en local (opción A, V-K1). Las funciones reales deben bloquear por parámetro.
- 21: resuelto en el modelo (M1 + ranura + índice único + V7; V-K2). **Nuevo riesgo 23:** A2 y B5 no tienen operación
  propia en el arnés. En producción sus INSERT de `memberships` deben tomar la ranura R3 X y R3 X del id nuevo.
- 24 (nuevo): la máquina anfitriona cambió durante la batería v0.3.6 (reinicio del contenedor). Los tiempos de las dos
  pasadas no son comparables.
