import os
from dataclasses import dataclass

# S2 (2026-12-22): POCG_TARGET=supabase -> todas las conexiones van al pooler compartido de Supabase (Supavisor, modo sesion)
# con UN usuario de conexion (pocg_ci) que cambia de rol con SET ROLE (ver pocg/pgconn.py y
# evidence/v038_supabase_s2/paso0_conexion/LEEME.md). La contrasena llega por PGPASSWORD (secreto de GitHub), nunca aqui.
TARGET = os.environ.get("POCG_TARGET", "local")
SUPA_REF = os.environ.get("POCG_SUPA_REF", "jtcozokrgvevddbfxttm")
SUPA_HOST = os.environ.get("POCG_SUPA_HOST", "aws-2-us-east-1.pooler.supabase.com")
SUPA_LOGIN = "pocg_ci"
SUPA_SESSION_PORT = int(os.environ.get("POCG_SUPA_SESSION_PORT", "5432"))
SUPA_TXN_PORT = int(os.environ.get("POCG_SUPA_TXN_PORT", "6543"))
# Solo para EMULAR el modo supabase contra el PostgreSQL local (pruebas del arnes): usuario sin ".ref", sin TLS, otra base.
SUPA_USER = os.environ.get("POCG_SUPA_USER", f"{SUPA_LOGIN}.{SUPA_REF}")
SUPA_DB = os.environ.get("POCG_SUPA_DB", "postgres")
SUPA_SSLMODE = os.environ.get("POCG_SUPA_SSLMODE", "require")
def supa_dsn(port=None):
    return (f"host={SUPA_HOST} port={port or SUPA_SESSION_PORT} dbname={SUPA_DB} user={SUPA_USER} "
            f"sslmode={SUPA_SSLMODE} connect_timeout=20")
# Celdas de inanicion cuya carga pgbench va por el pooler en modo TRANSACCION (no caben en las conexiones directas
# del plan gratuito: max_connections = 60). Decision documentada (opcion A, Ignacio 2026-12-22).
SUPA_TXN_STARV_WS = tuple(int(x) for x in os.environ.get("POCG_SUPA_TXN_WS", "128").split(",") if x)

ADMIN_DSN = os.environ.get("POCG_ADMIN_DSN", "host=127.0.0.1 port=54329 dbname=pocg user=postgres")
# v0.3.8 (DR6-1, DR6-3b; etapa 2): un DSN por rol. El rol antiguo pocg_test esta retirado (docs/DISENO_v038.md §12.3.1).
_BASE_DSN = "host=127.0.0.1 port=54329 dbname=pocg"
ROLE_DSN = {
    "app": os.environ.get("POCG_APP_DSN", f"{_BASE_DSN} user=pocg_app"),          # operaciones y pgbench
    "fixture": os.environ.get("POCG_FIXTURE_DSN", f"{_BASE_DSN} user=pocg_fixture"),  # datos de prueba y reinicio
    "inject": os.environ.get("POCG_INJECT_DSN", f"{_BASE_DSN} user=pocg_inject"),    # SOLO pocg.install.inject_corruption
    "observer": os.environ.get("POCG_OBSERVER_DSN", f"{_BASE_DSN} user=pocg_observer"),  # lectura + pg_monitor + senales
}
if TARGET == "supabase":
    ADMIN_DSN = supa_dsn()
    ROLE_DSN = {k: supa_dsn() for k in ROLE_DSN}
ROLE_NAME = {"app": "pocg_app", "fixture": "pocg_fixture", "inject": "pocg_inject", "observer": "pocg_observer",
             "owner": "pocg_owner"}
PG_LOG = os.environ.get("POCG_PG_LOG", "/var/lib/pocg/postgres.log")
PGBIN = os.environ.get("PGBIN", "/usr/lib/postgresql/16/bin")

T_MAX_HARNESS = 5.0          # s: tiempo maximo del arnes para declarar "no bloqueo" (C.8, propuesta)
T_MAX_STARVATION = 5.0       # s: T_max provisional [PENDIENTE valor] (C.9)
HARD_LIMIT_STARVATION = 60.0 # s: ningun intento puede quedar sin completar
LOCK_TIMEOUT_DET_MS = 30000  # lock_timeout holgado de las deterministas (C.8)
OP_TIMEOUT = 120.0           # s: limite del arnes para cualquier future (si se supera: inconcluso)
POLL_INTERVAL = 0.001        # s: intervalo de sondeo del observador (observacion, no coordinacion)


@dataclass(frozen=True)
class Profile:
    name: str
    det_reps: int        # por escenario y orden
    race_reps: int       # por escenario
    mix_seconds: int
    mix_runs: int
    starv_attempts: int  # por operacion y por W
    starv_ws: tuple
    int19_valid: int
    mut_reps: int        # por escenario y orden en pruebas de mutacion
    cost_reps: int
    f1_lat_reps: int
    passes: int          # veces que se ejecuta toda la bateria con semillas distintas
    complete: bool       # True solo si respeta TODAS las repeticiones de C.10
    # verificaciones adicionales (2026-12-16 08:05): cobertura del protocolo de aviso, colisiones, J-expire
    cov_reps: int = 3        # auditorias por operacion (positiva y por cada bloqueo omitido)
    col_det_reps: int = 200  # colision: por orden en CON-39-col
    col_race_reps: int = 1000  # colision: carrera libre por variante
    col_dl_reps: int = 1000  # colision: pares con orden de ids invertido (interbloqueo)
    j_race_reps: int = 1000  # J-expire frente a TURN_END en carrera libre


SMOKE = Profile("smoke", det_reps=10, race_reps=100, mix_seconds=20, mix_runs=2,
                starv_attempts=20, starv_ws=(8, 32, 128), int19_valid=20,
                mut_reps=5, cost_reps=5, f1_lat_reps=50, passes=1, complete=False,
                cov_reps=1, col_det_reps=5, col_race_reps=20, col_dl_reps=20, j_race_reps=20)
FULL = Profile("full", det_reps=200, race_reps=10000, mix_seconds=1800, mix_runs=2,
               starv_attempts=1000, starv_ws=(8, 32, 128), int19_valid=20,
               mut_reps=20, cost_reps=50, f1_lat_reps=500, passes=2, complete=True)
PROFILES = {"smoke": SMOKE, "full": FULL}
SEEDS_BY_PASS = {1: 1001, 2: 2002}
