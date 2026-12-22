# S2 paso 0 — conexión desde GitHub Actions a Supabase

Workflow `.github/workflows/s2-conexion.yml` (runner ubuntu-24.04, IPv4) → pooler compartido Supavisor en modo sesión,
usuario `pocg_ci.jtcozokrgvevddbfxttm` (contraseña en el secreto POCG_DB_PASSWORD; nunca en el repo ni en el chat).
Resultados publicados por el propio workflow en la rama `s2-resultados` (la API de Actions no es accesible desde aquí).

| Corrida | Resultado |
|---|---|
| 20261222T193824Z_cdc3cce | host incorrecto (aws-0 / aws-1: "tenant/user not found") |
| 20261222T194042Z_5f78894 | host correcto: **aws-2-us-east-1.pooler.supabase.com**; roles y search_path NO aplicados |
| 20261222T194245Z_65d8daa | roles OK, avisos OK; observador falla (pid del cliente no es el del servidor) |
| 20261222T194410Z_0c18879 | **6/6 comprobaciones OK** |

## Hallazgos que obligan a adaptar el arnés para S2 (no son fallos de la PoC)
1. El host del pooler no se deduce de la región (cluster `aws-2`).
2. **Supavisor ignora las opciones de arranque** (`options=-c role=… -c search_path=… -c lock_timeout=… -c pocg.guard=on`):
   hay que fijarlas con `SET` después de conectar. En el arnés afecta a db.connect / install.connect_as.
3. **El pid que ve el cliente es de Supavisor, no del backend** (p. ej. cliente 156004518 vs servidor 10448): el observador,
   pg_blocking_pids y pg_terminate_backend deben usar `SELECT pg_backend_pid()`. La cancelación de protocolo (`conn.cancel()`)
   tampoco es fiable; hay que comprobar si el arnés la usa.
4. Un solo usuario de conexión (`pocg_ci`) con `SET ROLE`: `current_user` es el rol correcto, `session_user` es `pocg_ci`.
   La comprobación del arnés "session_user = rol" no puede cumplirse; se sustituye por current_user = rol y session_user = pocg_ci
   (desviación documentada).
5. **Límite de 15 clientes simultáneos** en modo sesión (pool_size = 15, EMAXCONNSESSION). La mezcla usa ~20 conexiones
   (16 trabajadores + J-expire + datos + verificación) y la inanición W = 32 y W = 128. Pendiente de decisión; no se reduce nada en silencio.
6. Latencia p50 ≈ 2,3 ms por consulta (local ≈ 0,1 ms): las pruebas serán más lentas; los tiempos T_max de inanición deben
   leerse con esa latencia.
