"""Infraestructura comun: esquema aislado por ejecucion, registro JSONL, extractos del log del servidor,
agregados y clasificacion PASS / FAIL / INCONCLUSIVE."""
import hashlib, json, os, re, threading, time, datetime, subprocess, platform, getpass
import psycopg
from . import pgconn
from . import config, db

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASS, FAIL, INCONCLUSIVE = "PASS", "FAIL", "INCONCLUSIVE"
INVALID_HARNESS = "INVALID_HARNESS"   # v0.3.6: precondicion del arnes incumplida (p. ej. estado inicial contaminado); nunca FAIL de una operacion


class Jsonl:
    def __init__(self, path):
        self.path = path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.f = open(path, "a", buffering=1)
        self.lock = threading.Lock()

    def write(self, rec):
        line = json.dumps(rec, default=str, ensure_ascii=False)
        with self.lock:
            self.f.write(line + "\n")

    def close(self):
        self.f.close()


class LogTail:
    """Extractos del log del servidor (deadlock detected, esperas de bloqueo) desde un desplazamiento."""
    PAT = re.compile(r"deadlock detected|still waiting for|acquired .*Lock after|canceling statement due to lock timeout")

    def __init__(self, path=config.PG_LOG):
        self.path = path
        self.ok = os.path.exists(path) and os.access(path, os.R_OK)

    def offset(self):
        return os.path.getsize(self.path) if self.ok else 0

    def read_since(self, off):
        if not self.ok:
            return []
        with open(self.path, "rb") as f:
            f.seek(off)
            data = f.read().decode("utf-8", "replace")
        return data.splitlines()

    def extract(self, off):
        lines = self.read_since(off)
        return [l for l in lines if self.PAT.search(l)]

    def count_deadlocks(self, off):
        return sum(1 for l in self.read_since(off) if "deadlock detected" in l)

    def count_lock_timeouts(self, off):
        return sum(1 for l in self.read_since(off) if "due to lock timeout" in l)


class StatDeadlocks:
    """S2 (Supabase): no hay acceso al log del servidor. Sustituto: contador pg_stat_database.deadlocks de la base
    (lo incrementa PostgreSQL por cada interbloqueo detectado, en cualquier sesion). Mismo interfaz que LogTail:
    offset() = valor del contador; count_deadlocks(off) = incremento desde off. Los lock_timeout no tienen contador:
    count_lock_timeouts devuelve None (no disponible; los 55P03 siguen contandose por SQLSTATE en el cliente)."""
    ok = True
    source = "pg_stat_database.deadlocks"

    def _read(self):
        time.sleep(1.2)          # las estadisticas se vuelcan a memoria compartida como mucho cada ~1 s
        with pgconn.connect(config.ADMIN_DSN, autocommit=True) as c:
            c.execute("SELECT pg_stat_clear_snapshot()")
            return int(c.execute("SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()").fetchone()[0])

    def offset(self):
        return self._read()

    def count_deadlocks(self, off):
        return self._read() - off

    def count_lock_timeouts(self, off):
        return None

    def extract(self, off):
        n = self.count_deadlocks(off)
        return [f"[pg_stat_database] deadlocks += {n} (sin acceso al log del servidor en Supabase)"]

    def read_since(self, off):
        return self.extract(off)


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def harness_version():
    h = hashlib.sha256()
    files = []
    for d in ("pocg", "sql", "scripts"):
        for dp, _, fs in os.walk(os.path.join(ROOT, d)):
            if "__pycache__" in dp:
                continue
            for fn in sorted(fs):
                files.append(os.path.join(dp, fn))
    for p in sorted(files):
        h.update(os.path.relpath(p, ROOT).encode()); h.update(sha256_file(p).encode())
    commit = None
    try:
        commit = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip() or None
        dirty = subprocess.run(["git", "-C", ROOT, "status", "--porcelain", "--", "pocg", "sql", "scripts", "run.sh", "requirements.txt"], capture_output=True, text=True).stdout.strip() != ""
    except Exception:
        dirty = None
    return {"source_tree_sha256": h.hexdigest(), "git_commit": commit, "git_dirty": dirty}


SHOW_PARAMS = ["server_version", "default_transaction_isolation", "log_lock_waits", "deadlock_timeout",
               "track_commit_timestamp", "log_line_prefix", "lock_timeout", "max_connections", "fsync",
               "synchronous_commit", "full_page_writes", "shared_buffers", "port"]


def environment(seeds, profile_name):
    with pgconn.connect(config.ROLE_DSN["observer"]) as c:
        ver = c.execute("SELECT version()").fetchone()[0]
        shows = {}
        for p in SHOW_PARAMS:
            try: shows[p] = c.execute(f"SHOW {p}").fetchone()[0]
            except Exception as e: shows[p] = f"<no legible: {type(e).__name__}>"; c.rollback()
    return {
        "select_version": ver, "show": shows,
        "os": platform.platform(), "python": platform.python_version(),
        "psycopg": psycopg.__version__, "libpq": psycopg.pq.version(),
        "schema_sha256": sha256_file(os.path.join(ROOT, "sql", "schema.sql")),
        "harness": harness_version(), "seeds": seeds, "profile": profile_name,
        "datetime_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "executed_by": f"{getpass.getuser()} (sesion automatizada de Claude en contenedor de nube; revisar y firmar por la persona responsable)",
        "target": ("SUPABASE pocg-pruebas via pooler Supavisor (S2; ver evidence/v038_supabase_s2)" if config.TARGET == "supabase"
                   else "PostgreSQL LOCAL (no es Supabase; no valida la fase 2)"),
        "supabase": ({"host": config.SUPA_HOST, "ref": config.SUPA_REF, "login": config.SUPA_LOGIN,
                      "txn_pooler_starv_ws": list(config.SUPA_TXN_STARV_WS)} if config.TARGET == "supabase" else None),
        "cpus": os.cpu_count(),
    }


class Run:
    """Una ejecucion: esquema aislado + carpeta de evidencia."""

    def __init__(self, out_dir, seed, profile):
        self.out_dir, self.seed, self.profile = out_dir, seed, profile
        os.makedirs(out_dir, exist_ok=True)
        self.schema = "pocg_" + hashlib.sha1(f"{out_dir}{time.time()}{os.getpid()}".encode()).hexdigest()[:10]
        self.log = StatDeadlocks() if config.TARGET == "supabase" else LogTail()
        self.writers = {}

    def writer(self, stage):
        if stage not in self.writers:
            self.writers[stage] = Jsonl(os.path.join(self.out_dir, f"{stage}.jsonl"))
        return self.writers[stage]

    def setup_schema(self):
        # v0.3.8 etapa 2 (DR6-1): propietario pocg_owner y privilegios por rol (sql/grants_v038.sql).
        from . import install, ops
        install.install_schema(self.schema, with_guard=(ops.MECH == "advisory"))   # etapa 3: X1 + T-V13

    def truncate(self):
        with db.connect(self.schema, "truncate", role="fixture") as c:
            c.execute("TRUNCATE help_turns, conversations, invitations, class_join_codes, class_enrollments, "
                      "assignments, classes, memberships, profiles, organizations CASCADE")

    def teardown(self, keep=False):
        for w in self.writers.values():
            w.close()
        if keep:
            return
        with pgconn.connect(config.ADMIN_DSN, autocommit=True) as a:
            a.execute(f"DROP SCHEMA IF EXISTS {self.schema} CASCADE")


def pct(vals, q):
    if not vals:
        return None
    s = sorted(vals)
    k = min(len(s) - 1, max(0, int(round(q / 100 * (len(s) - 1)))))
    return s[k]


def wait_stats(vals):
    return {"n": len(vals), "p50": pct(vals, 50), "p99": pct(vals, 99), "max": max(vals) if vals else None}


class Agg:
    """Agregador thread-safe por (escenario, orden)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.cells = {}

    def add(self, key, rec):
        with self.lock:
            c = self.cells.setdefault(key, dict(n=0, PASS=0, FAIL=0, INCONCLUSIVE=0, waits=[], failures={},
                                                 results={}, sqlstates={}, locks_expected=0, locks_observed=0,
                                                 v_viol=0, deadlocks=0, p55P03=0))
            c["n"] += 1
            c[rec["status"]] += 1
            for f in rec.get("failures", []):
                k = f.split(":")[0]
                c["failures"][k] = c["failures"].get(k, 0) + 1
            for r in rec.get("results_pair", []) or []:
                pass
            rp = rec.get("results_pair")
            if rp:
                k = " | ".join(str(x) for x in rp)
                c["results"][k] = c["results"].get(k, 0) + 1
            if rec.get("wait_s") is not None:
                c["waits"].append(rec["wait_s"])
            if rec.get("expected_lock"):
                c["locks_expected"] += 1
                if rec.get("lock_observed"):
                    c["locks_observed"] += 1
            for s in rec.get("sqlstates", []):
                c["sqlstates"][s] = c["sqlstates"].get(s, 0) + 1
                if s == "40P01": c["deadlocks"] += 1
                if s == "55P03": c["p55P03"] += 1
            if rec.get("v_violation"):
                c["v_viol"] += 1

    def summary(self):
        out = {}
        for k, c in self.cells.items():
            d = {kk: vv for kk, vv in c.items() if kk != "waits"}
            d["wait_s"] = wait_stats(c["waits"])
            out["/".join(str(x) for x in k)] = d
        return out
