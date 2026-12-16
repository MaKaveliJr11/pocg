# Riesgos que esta prueba local NO cubre

1. **Supabase no se ha probado.** Todo corre en PostgreSQL 16.15 local, con fsync/synchronous_commit desactivados (acelera, no cambia la semantica de bloqueos). La fase 2 (conexion directa y pooler en modo transaccion, roles sin superusuario, version y parametros reales) sigue sin hacerse.
2. **Operaciones simplificadas.** Una funcion real puede omitir un bloqueo R3/R4 que aqui si esta; lo cubre la revision estatica del inventario (accion 5 de D) y repetir PoC-G con las funciones reales.
3. **Sin RLS, SECURITY DEFINER ni privilegios** (rol de prueba con todos los privilegios): PoC-D.
4. **Sin presupuesto (R12), proveedor ni orquestador/Δ**: PoC-F y pruebas del orquestador.
5. **Volumen**: tablas pequenas, sin autovacuum relevante ni multixact masivos. La inanicion de E8a esta ligada a multixacts de filas con muchos bloqueadores compartidos: en produccion puede ser peor o mejor.
6. **Generador de carga**: pgbench en una maquina de 2 CPU que tambien aloja PostgreSQL y el arnes; la carga y el servidor compiten por CPU. Esto afecta a la intensidad real de la contencion y a los tiempos absolutos.
7. **Escenarios que ajustan C.4** (D-1, D-3): ver `DESVIACIONES.md`; el hueco O-1 (P2 usa turnos no vencidos, V3 no) queda abierto en la especificacion.
8. **Una aprobacion acota, no demuestra** (C.10): con 200 repeticiones por combinacion deterministas se detectan defectos con p >= 1,5 % con 95 % de probabilidad, y con 10.000 en carrera libre p >= 0,03 %.
9. **T_max = 5 s** es un valor provisional [PENDIENTE]; el resultado de inanicion depende de el.
10. **El arnes es Python con hilos** para las sesiones del par T1/T2 y la mezcla; para la inanicion la carga viene de pgbench. El tiempo medido por intento incluye la latencia de Python (milisegundos).
