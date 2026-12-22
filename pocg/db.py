"""Sesiones independientes (una conexion directa por sesion), observador de bloqueos y utilidades."""
import threading, time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
import psycopg
from . import pgconn
from . import config


def connect(schema, app="pocg", lock_timeout_ms=None, dsn=None, guard=False, role="app"):
    """guard=True activa la guardia de cobertura de bloqueos de aviso (sql/guard_advisory.sql) en esta sesion.
    role (v0.3.8, DR6-1): 'app' (operaciones; por defecto, minimo privilegio), 'fixture' (datos de prueba y reinicio),
    'observer' (lectura, pg_monitor y senales a backends), 'owner' (DDL de esquemas auxiliares: el superusuario con
    SET ROLE pocg_owner). 'inject' no se ofrece aqui: solo pocg.install.inject_corruption."""
    if role not in ("app", "fixture", "observer", "owner"):
        raise ValueError(f"rol no permitido en db.connect: {role}")
    opts = f"-c search_path={schema} -c default_transaction_isolation=read\\ committed"
    if role == "owner":
        opts += " -c role=pocg_owner"
        dsn = dsn or config.ADMIN_DSN
    elif config.TARGET == "supabase":          # S2: un solo usuario de conexion; el rol se toma con SET ROLE
        opts += f" -c role={config.ROLE_NAME[role]}"
    if guard:
        opts += " -c pocg.guard=on"
    if lock_timeout_ms is not None:
        opts += f" -c lock_timeout={int(lock_timeout_ms)}"
    c = pgconn.connect(dsn or config.ROLE_DSN[role], autocommit=True, options=opts, application_name=app)
    cu = c.execute("SELECT current_user").fetchone()[0]
    if cu != config.ROLE_NAME[role]:          # dsn-current-user (§12.3.1): una conexion nunca usa otro rol
        c.close()
        raise RuntimeError(f"ARNES INVALIDO: db.connect(role={role}) con current_user={cu}")
    return c


class Session:
    """Una conexion + un hilo propio: permite lanzar un paso que bloquea y seguir observando."""

    def __init__(self, schema, name, lock_timeout_ms=config.LOCK_TIMEOUT_DET_MS, guard=None):
        from . import ops
        self.name = name
        self.guard = (ops.MECH == "advisory") if guard is None else guard
        self.conn = connect(schema, f"{name}:idle", lock_timeout_ms, guard=self.guard, role="app")
        self.pid = pgconn.backend_pid(self.conn)
        self.ex = ThreadPoolExecutor(max_workers=1, thread_name_prefix=name)

    def submit(self, fn, *a, **kw):
        return self.ex.submit(fn, self.conn, *a, **kw)

    def reset(self):
        try:
            if self.conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                self.conn.execute("ROLLBACK")
            self.conn.execute("SELECT set_config('application_name', %s, false)", (f"{self.name}:idle",))
        except Exception:
            raise

    def close(self):
        try:
            self.ex.shutdown(wait=False, cancel_futures=True)
            self.conn.close()
        except Exception:
            pass


class Observer:
    """Conexion aparte que consulta pg_stat_activity / pg_blocking_pids / pg_locks."""

    def __init__(self, schema):
        self.conn = connect(schema, "observer:idle", 5000, role="observer")
        self.pid = pgconn.backend_pid(self.conn)

    def snapshot(self, pids):
        rows = self.conn.execute(
            "SELECT pid, state, wait_event_type, wait_event, pg_blocking_pids(pid), application_name, left(query,160) "
            "FROM pg_stat_activity WHERE pid = ANY(%s) ORDER BY pid", (list(pids),)).fetchall()
        return [dict(pid=r[0], state=r[1], wait_event_type=r[2], wait_event=r[3], blocking=list(r[4]),
                     application_name=r[5], query=r[6]) for r in rows]

    def waiting_locks(self, pid):
        rows = self.conn.execute(
            "SELECT locktype, mode, coalesce(relation::regclass::text,''), coalesce(transactionid::text,''), "
            "coalesce(page::text,''), coalesce(tuple::text,'') FROM pg_locks WHERE pid=%s AND NOT granted", (pid,)).fetchall()
        return [dict(locktype=r[0], mode=r[1], relation=r[2], transactionid=r[3], page=r[4], tuple=r[5]) for r in rows]

    def wait_blocked(self, waiter_pid, holder_pid, fut, expected_step, t_max):
        """Observa hasta ver a `waiter` en wait_event_type='Lock' bloqueada por `holder`.
        Devuelve dict con status: blocked | wrong_step | not_blocked_finished | timeout."""
        t0 = time.monotonic()
        while True:
            row = self.conn.execute(
                "SELECT wait_event_type, wait_event, pg_blocking_pids(pid), application_name, left(query,160) "
                "FROM pg_stat_activity WHERE pid=%s", (waiter_pid,)).fetchone()
            if row and row[0] == "Lock" and holder_pid in row[2]:
                step = (row[3] or "").split(":", 1)[-1]
                if expected_step is not None and step != expected_step:
                    # pg_stat_activity puede dar una lectura no atomica (wait_event de un paso, query/application_name del anterior):
                    # se relee varias veces antes de declarar "paso equivocado".
                    for _ in range(40):
                        time.sleep(config.POLL_INTERVAL)
                        r2 = self.conn.execute("SELECT wait_event_type, wait_event, pg_blocking_pids(pid), application_name, left(query,160) "
                                               "FROM pg_stat_activity WHERE pid=%s", (waiter_pid,)).fetchone()
                        if r2 and r2[0] == "Lock" and holder_pid in r2[2] and (r2[3] or "").split(":", 1)[-1] == expected_step:
                            row, step = r2, expected_step
                            break
                obs = dict(status="blocked" if (expected_step is None or step == expected_step) else "wrong_step",
                           step=step, wait_event=row[1], blocked_by=list(row[2]), query=row[4],
                           t_observed=time.monotonic(), waited_for_obs=time.monotonic() - t0,
                           pg_locks=self.waiting_locks(waiter_pid),
                           activity=self.snapshot([waiter_pid, holder_pid]))
                return obs
            if fut.done():
                return dict(status="not_blocked_finished", t_observed=time.monotonic(),
                            waited_for_obs=time.monotonic() - t0,
                            activity=self.snapshot([waiter_pid, holder_pid]))
            if time.monotonic() - t0 > t_max:
                return dict(status="timeout", t_observed=time.monotonic(), waited_for_obs=t_max,
                            activity=self.snapshot([waiter_pid, holder_pid]))
            time.sleep(config.POLL_INTERVAL)

    def close(self):
        try: self.conn.close()
        except Exception: pass


def terminate_backends(pids):
    with pgconn.connect(config.ADMIN_DSN, autocommit=True) as c:
        for p in pids:
            c.execute("SELECT pg_terminate_backend(%s)", (p,))


class Rig:
    """Par de sesiones T1/T2 + observador + conexion de fixtures/verificacion, reutilizables."""

    def __init__(self, schema, lock_timeout_ms=config.LOCK_TIMEOUT_DET_MS):
        self.schema = schema
        self.lock_timeout_ms = lock_timeout_ms
        self._open()

    def _open(self):
        self.s1 = Session(self.schema, "T1", self.lock_timeout_ms)
        self.s2 = Session(self.schema, "T2", self.lock_timeout_ms)
        self.obs = Observer(self.schema)
        self.fx = connect(self.schema, "fixtures:idle", 30000, role="fixture")   # fixtures y verificaciones

    def recover(self):
        """Tras un error del arnes: mata las sesiones, las reabre."""
        try: terminate_backends([self.s1.pid, self.s2.pid])
        except Exception: pass
        self.close()
        self._open()

    def reset(self):
        self.s1.reset(); self.s2.reset()

    def close(self):
        for s in (self.s1, self.s2): s.close()
        self.obs.close()
        try: self.fx.close()
        except Exception: pass
