"""Inanicion (C.8/C.9): E8a y C3 bajo carga continua de bloqueos compartidos generada con pgbench (procesos en C, sin GIL).
- E8a: W sesiones F1 continuas sobre la MISMA membresia/clase + 4 sondeos F7 (R3 C + R4 C, cada 2 s); se miden N intentos de E8a.
- C3: W sesiones F1 de W estudiantes distintos sobre R4 compartido de la clase objetivo; se miden N intentos de C3
  (cada intento sobre una clase archivada distinta, que el arnes mueve a `cur_target`).
Criterios (C.9): >= 99,9 % de los intentos en < T_max (5 s, provisional) para cada W y ninguno sin completar en 60 s."""
import os, signal, subprocess, time, uuid, traceback, threading
from concurrent.futures import TimeoutError as FutTimeout
import psycopg
from . import config, db, fixtures as F
from .harness import PASS, FAIL, INCONCLUSIVE, wait_stats, pct
from .ops import E8a, C3, F1
from . import ops as OPS


class CellMonitor:
    """Registro de esperas y bloqueos durante una celda (no coordina nada; solo observa):
    - muestreo de pg_stat_activity cada 100 ms: backends en espera por (wait_event_type, wait_event) y espera de la sesion medida;
    - sonda de latencia del chat: una F1 (mismo mecanismo) cada 200 ms en su propia sesion, sobre el recurso disputado;
    - rendimiento de la carga: turnos insertados por segundo durante la ventana de medicion."""

    def __init__(self, schema, measured_pid, probe_params_fn):
        self.schema, self.measured_pid, self.probe_params_fn = schema, measured_pid, probe_params_fn
        self.stop_ev = threading.Event()
        self.samples = 0; self.waits = {}; self.measured_waits = {}; self.max_waiting = 0
        self.probe_lat = []; self.probe_res = {}; self.errors = []
        self.t0 = time.monotonic()
        self.conn = db.connect(schema, "starv-monitor", 5000, role="observer")
        self.turns0 = self.conn.execute("SELECT count(*) FROM help_turns").fetchone()[0]
        self.th = [threading.Thread(target=self._sample, daemon=True), threading.Thread(target=self._probe, daemon=True)]
        for t in self.th: t.start()

    def _sample(self):
        c = db.connect(self.schema, "starv-sampler", 5000, role="observer")
        try:
            while not self.stop_ev.wait(0.1):
                rows = c.execute("SELECT pid, wait_event_type, wait_event FROM pg_stat_activity "
                                 "WHERE wait_event_type = 'Lock' AND datname = current_database()").fetchall()
                self.samples += 1; self.max_waiting = max(self.max_waiting, len(rows))
                for pid, wt, we in rows:
                    k = f"{wt}:{we}"; self.waits[k] = self.waits.get(k, 0) + 1
                    if pid == self.measured_pid: self.measured_waits[k] = self.measured_waits.get(k, 0) + 1
        except Exception as e:
            self.errors.append(f"sampler: {type(e).__name__}: {e}")
        finally:
            c.close()

    def _probe(self):
        c = db.connect(self.schema, "starv-probe-F1", 60000, role="app")
        try:
            while not self.stop_ev.wait(0.2):
                p = self.probe_params_fn(c)
                if not p: continue
                op = F1(label_steps=False, **p)
                t = time.monotonic(); out = op.run_all(c); self.probe_lat.append(time.monotonic() - t)
                r = out["result"] or out["sqlstate"]; self.probe_res[r] = self.probe_res.get(r, 0) + 1
        except Exception as e:
            self.errors.append(f"probe: {type(e).__name__}: {e}")
        finally:
            c.close()

    def stop(self):
        self.stop_ev.set()
        for t in self.th: t.join(timeout=70)
        el = time.monotonic() - self.t0
        turns = self.conn.execute("SELECT count(*) FROM help_turns").fetchone()[0] - self.turns0
        self.conn.close()
        return dict(window_s=el, load_turns_inserted=turns, load_f1_tps=turns / el if el > 0 else None,
                    lock_wait_samples=dict(samples=self.samples, interval_s=0.1, by_wait_event=self.waits,
                                           measured_session=self.measured_waits, max_backends_waiting=self.max_waiting),
                    f1_probe=dict(latency_s=wait_stats(self.probe_lat) | {"p95": pct(self.probe_lat, 95), "p999": pct(self.probe_lat, 99.9)},
                                  results=self.probe_res, over_5s=sum(1 for d in self.probe_lat if d > 5.0)),
                    monitor_errors=self.errors)

PGBENCH = os.path.join(config.PGBIN, "pgbench")
POOL_MODE = lambda W: ("transaction" if (config.TARGET == "supabase" and W in config.SUPA_TXN_STARV_WS) else ("session" if config.TARGET == "supabase" else "direct"))


def _f1_script(org, S=None, K=None, T=None, E=None, dynamic=False, W=0):
    """Script pgbench de F1 simplificada (mismos pasos que ops.F1) segun el mecanismo OPS.MECH.
    Estatico (E8a) o dinamico (C3: clase actual en cur_target)."""
    head = ""
    if dynamic:
        head = (f"\\set idx random(1, {W})\n"
                "SELECT target_class AS cls FROM cur_target \\gset\n"
                "SELECT e.id AS enr, e.student_membership_id AS stu, a.id AS asg FROM class_enrollments e "
                "JOIN assignments a ON a.class_id = e.class_id WHERE e.class_id = ':cls' AND e.student_membership_id = "
                "(SELECT student FROM starv_students WHERE idx = :idx) \\gset\n")
        s, k, t, e = "':stu'", "':cls'", "':asg'", "':enr'"
    else:
        s, k, t, e = (f"'{v}'" for v in (S, K, T, E))
    o = f"'{org}'"
    conv = f"(SELECT id FROM conversations WHERE assignment_id = {t} AND student_membership_id = {s})"
    if OPS.MECH == "advisory":
        locks = (f"SELECT pg_advisory_xact_lock_shared(pocg_akey(1, 1, {o}::uuid));\n"
                 f"SELECT pg_advisory_xact_lock_shared(pocg_akey(3, 1, {s}::uuid));\n"
                 f"SELECT pg_advisory_xact_lock_shared(pocg_akey(4, 1, {k}::uuid));\n"
                 f"SELECT pg_advisory_xact_lock_shared(pocg_akey(5, 1, {t}::uuid));\n"
                 f"SELECT pg_advisory_xact_lock_shared(pocg_akey(7, 1, {e}::uuid));\n")
        r8 = (f"SELECT pg_advisory_xact_lock(pocg_akey(8, 1, {conv}));\n"
              f"SELECT id FROM conversations WHERE assignment_id = {t} AND student_membership_id = {s} FOR NO KEY UPDATE;\n")
    else:   # rows y gate (en gate, la primera sentencia ES la compuerta R0 compartida: fila de organizations FOR SHARE)
        locks = (f"SELECT id FROM organizations WHERE id = {o} FOR SHARE;\n"
                 f"SELECT id FROM memberships WHERE id = {s} FOR SHARE;\n"
                 f"SELECT id FROM classes WHERE id = {k} FOR SHARE;\n"
                 f"SELECT id FROM assignments WHERE id = {t} FOR SHARE;\n"
                 f"SELECT id FROM class_enrollments WHERE id = {e} FOR SHARE;\n")
        r8 = f"SELECT id FROM conversations WHERE assignment_id = {t} AND student_membership_id = {s} FOR NO KEY UPDATE;\n"
    return head + "BEGIN;\n" + locks + (
        f"SELECT 1 FROM memberships m JOIN class_enrollments en ON en.student_membership_id = m.id WHERE m.id = {s} AND en.id = {e} AND m.status='active' AND en.status='active';\n"
        f"INSERT INTO conversations (id, assignment_id, student_membership_id) VALUES (gen_random_uuid(), {t}, {s}) ON CONFLICT (assignment_id, student_membership_id) DO NOTHING;\n"
        + r8 +
        f"INSERT INTO help_turns (id, conversation_id, status, expires_at) SELECT gen_random_uuid(), id, 'reserved', pocg_clock() + interval '10 minutes' FROM conversations WHERE assignment_id = {t} AND student_membership_id = {s} AND EXISTS (SELECT 1 FROM classes WHERE id = {k} AND status = 'active');\n"
        "COMMIT;\n")


def _poll_script(org, S=None, K=None, dynamic=False, W=0):
    """Sondeo tipo F7 (R3 C + R4 C) cada 2 s, segun OPS.MECH (en gate: R0 compartido primero)."""
    if dynamic:
        head = (f"\\set idx random(1, {W})\nSELECT target_class AS cls FROM cur_target \\gset\n"
                "SELECT student AS stu FROM starv_students WHERE idx = :idx \\gset\n")
        s, k = "':stu'", "':cls'"
    else:
        head, s, k = "", f"'{S}'", f"'{K}'"
    if OPS.MECH == "advisory":
        body = (f"SELECT pg_advisory_xact_lock_shared(pocg_akey(3, 1, {s}::uuid));\n"
                f"SELECT pg_advisory_xact_lock_shared(pocg_akey(4, 1, {k}::uuid));\n")
    else:
        body = ((f"SELECT id FROM organizations WHERE id = '{org}' FOR SHARE;\n" if OPS.MECH == "gate" else "") +
                f"SELECT id FROM memberships WHERE id = {s} FOR SHARE;\nSELECT id FROM classes WHERE id = {k} FOR SHARE;\n")
    return head + "BEGIN;\n" + body + "COMMIT;\n\\sleep 2 s\n"


def _supa_script(script, schema):
    """S2 (Supabase): el pooler ignora PGOPTIONS y, en modo transaccion, cada transaccion puede ir a otro backend. Cada
    iteracion fija su rol y parametros con SET LOCAL dentro de su propia transaccion; las lecturas previas del script
    dinamico (\\gset de cur_target/starv_students) pasan a hacerse dentro de esa misma transaccion (read committed: mismo
    resultado). La guardia se fija explicitamente a off (en local la carga tampoco la activaba)."""
    head, sep, rest = script.partition("BEGIN;\n")
    if not sep:
        raise RuntimeError("ARNES INVALIDO: script pgbench sin BEGIN")
    pre = (f"SET LOCAL ROLE pocg_app;\nSET LOCAL search_path TO {schema};\nSET LOCAL lock_timeout = 60000;\n"
           "SET LOCAL pocg.guard = 'off';\nSET LOCAL application_name = 'pocg_load';\n")
    meta = "".join(l + "\n" for l in head.splitlines() if l.startswith("\\set"))
    sql_head = "".join(l + "\n" for l in head.splitlines() if l and not l.startswith("\\set"))
    return meta + "BEGIN;\n" + pre + sql_head + rest


class Load:
    def __init__(self, schema, scripts, outdir, tag, W=None):
        self.procs, self.files = [], []
        if config.TARGET == "supabase":
            self.port = config.SUPA_TXN_PORT if W in config.SUPA_TXN_STARV_WS else config.SUPA_SESSION_PORT
            env = dict(os.environ, PGSSLMODE=config.SUPA_SSLMODE, PGAPPNAME="pocg_load")
            base = [PGBENCH, "-n", "-h", config.SUPA_HOST, "-p", str(self.port), "-U", config.SUPA_USER, config.SUPA_DB]
            scripts = [(n, _supa_script(sc, schema), cl, j) for n, sc, cl, j in scripts]
        else:
            self.port = 54329
            env = dict(os.environ, PGOPTIONS=f"-c search_path={schema} -c lock_timeout=60000", PGAPPNAME="pocg_load")
            base = [PGBENCH, "-n", "-h", "127.0.0.1", "-p", "54329", "-U", "pocg_app", "pocg"]   # v0.3.8 etapa 2: la carga son operaciones
        for i, (name, script, clients, jobs) in enumerate(scripts):
            path = os.path.join(outdir, f"{tag}_{name}.sql")
            open(path, "w").write(script)
            self.files.append(path)
            cmd = base[:-1] + ["-c", str(clients), "-j", str(jobs), "-T", "7200", "-f", path, base[-1]]
            self.procs.append(subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))

    def stop(self):
        outs = []
        for p in self.procs:
            if p.poll() is None:
                p.terminate()   # SIGTERM: SIGINT se ignora en procesos lanzados en segundo plano
        for p in self.procs:
            try:
                o, e = p.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                p.kill(); o, e = p.communicate()
            outs.append(dict(returncode=p.returncode, stdout_tail=(o or "")[-1200:], stderr_tail=(e or "")[-1200:]))
        return outs

    def alive(self):
        return all(p.poll() is None for p in self.procs)


def _attempt(s, op, rec, durs, results):
    """Ejecuta un intento; devuelve True si hay que seguir. Registra duracion y resultado."""
    t = time.monotonic()
    try:
        out = s.submit(op.run_all).result(timeout=config.HARD_LIMIT_STARVATION + 5)
    except FutTimeout:
        durs.append(time.monotonic() - t); results.append("SIN_COMPLETAR")
        rec["failures"].append("starvation:intento sin completar tras el limite duro")
        try: db.terminate_backends([s.pid])
        except Exception: pass
        return False
    durs.append(time.monotonic() - t); results.append(out["result"] or out["sqlstate"])
    if out["sqlstate"]:
        rec["sqlstates"].append(out["sqlstate"])
        rec["failures"].append(f"sqlstate:{out['sqlstate']} {out['error']}")
    return True


def _early_stop(rec, durs, planned, t_max, hard):
    """Parada anticipada EXPLICITA y registrada cuando el rechazo ya es inevitable (no es una reduccion silenciosa):
    mas intentos > T_max de los que admite el 99,9 % sobre los planificados, o 3 intentos >= 60 s."""
    over = sum(1 for d in durs if d > t_max)
    hard_n = sum(1 for d in durs if d >= hard)
    allowed = int(planned * 0.001)
    if over > allowed or hard_n >= 3:
        rec["early_stop"] = dict(executed=len(durs), planned=planned, over_tmax=over, hard_violations=hard_n,
                                 reason="rechazo inevitable por C.9; intentos restantes NO ejecutados")
        return True
    return False


def _drain(admin):
    """Tras parar pgbench: termina y espera a que desaparezcan sus backends (si no, TRUNCATE del arnes choca con la carga)."""
    with db.connect("public", "starv-drain", 5000, role="observer") as o:   # senal a backends de pocg_app
        o.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name='pocg_load'")
    _wait(lambda: admin.execute("SELECT count(*) FROM pg_stat_activity WHERE application_name='pocg_load'").fetchone()[0] == 0, 30, "drenar carga")


def _free_pooled(rec=None, max_backends=14, timeout=120):
    """S2 (Supabase): tras una celda en modo sesion, el pooler deja abiertos e inactivos los backends de los clientes que se
    desconectaron (application_name = 'Supavisor', sin cliente). En modo transaccion, esos backends mas los del nuevo pool
    superan el limite de la base (53) y PostgreSQL rechaza conexiones (visto en starv_check_pool44, E8a W=128). Antes de cada
    celda se terminan SOLO esos backends inactivos sin cliente y se espera a que el total del usuario de conexion baje."""
    if config.TARGET != "supabase":
        return
    t0 = time.monotonic(); killed = 0
    with db.connect("public", "starv-free", 5000, role="observer") as o:
        while True:
            killed += sum(1 for r in o.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = %s AND state = 'idle' "
                "AND application_name = 'Supavisor'", (config.SUPA_LOGIN,)).fetchall() if r[0])
            n = o.execute("SELECT count(*) FROM pg_stat_activity WHERE usename = %s", (config.SUPA_LOGIN,)).fetchone()[0]
            if n <= max_backends:
                break
            if time.monotonic() - t0 > timeout:
                raise RuntimeError(f"timeout esperando: liberar conexiones del pooler (quedan {n})")
            time.sleep(1)
    if rec is not None:
        rec["pooled_backends_freed"] = killed


def _wait(fn, timeout, what):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if fn(): return True
        time.sleep(0.01)
    raise RuntimeError(f"timeout esperando: {what}")


def _monitor_checks(rec, probe_ok=("OK",)):
    m = rec.get("monitor") or {}
    for e in m.get("monitor_errors", []):
        rec["inconclusive"].append("monitor: " + e)
    for r, n in (m.get("f1_probe", {}).get("results") or {}).items():
        if r not in probe_ok:
            if r in ("40P01", "55P03") or (isinstance(r, str) and len(r) == 5 and r[:2].isdigit()):
                rec["sqlstates"] += [r] * n
                rec["failures"].append(f"sqlstate:{r} x{n} en la sonda F1")
            else:
                rec["failures"].append(f"result_mismatch:sonda F1 devolvio {r} x{n}")


def _summ(rec, durs, results, t_max, hard, probe_ok=("OK",)):
    _monitor_checks(rec, probe_ok)
    over = sum(1 for d in durs if d > t_max)
    rec["attempts"] = len(durs); rec["attempts_planned"] = rec.get("attempts_planned", len(durs)); rec["over_tmax"] = over
    rec["pct_under_tmax"] = 100.0 * (len(durs) - over) / max(1, len(durs))
    rec["wait_s"] = wait_stats(durs)
    rec["max_s"] = max(durs) if durs else None
    rec["results"] = {r: results.count(r) for r in set(results)}
    if len(durs) and (rec["pct_under_tmax"] < 99.9 or over > int(rec["attempts_planned"] * 0.001)):
        rec["failures"].append(f"starvation:{rec['pct_under_tmax']:.3f}% < 99,9 % de intentos bajo T_max={t_max}s")
    if any(d >= hard for d in durs) or "SIN_COMPLETAR" in results:
        rec["failures"].append(f"starvation:algun intento >= {hard}s sin completar")


def run_e8a(run_, W, attempts, writer, outdir, t_max=config.T_MAX_STARVATION):
    rec = dict(kind="starvation", scenario="STARV-E8a", order=f"W={W}", W=W, attempts_planned=attempts, status=PASS, failures=[], inconclusive=[], sqlstates=[])
    rec["pool_mode"] = POOL_MODE(W)   # S2: direct (local) | session | transaction (Supabase)
    load = None; mon = None
    admin = db.connect(run_.schema, "starv-admin", 60000, role="fixture")
    off = run_.log.offset()
    try:
        with admin.transaction():
            x = F.base(admin)
            E = F.add_enrollment(admin, x, x.S1, x.K1, "active")
        script_f1 = _f1_script(x.org, x.S1, x.K1, x.T1, E)
        script_poll = _poll_script(x.org, x.S1, x.K1)
        _free_pooled(rec)
        load = Load(run_.schema, [("f1", script_f1, W, 2), ("poll", script_poll, 4, 1)], outdir, f"e8a_W{W}", W=W)
        _wait(lambda: load.alive() and admin.execute("SELECT count(*) FROM help_turns").fetchone()[0] > 20, 60, "carga F1 activa")
        rec["load_active_backends"] = admin.execute("SELECT count(*) FROM pg_stat_activity WHERE application_name='pocg_load'").fetchone()[0]
        s = db.Session(run_.schema, "T1", 60000, guard=False)   # sin guardia: no altera la medicion de tiempos
        mon = CellMonitor(run_.schema, s.pid, lambda c: dict(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=E))
        durs, results = [], []
        for i in range(attempts):
            op = E8a(member=x.S1, label_steps=False)
            cont = _attempt(s, op, rec, durs, results)
            es = _early_stop(rec, durs, attempts, t_max, config.HARD_LIMIT_STARVATION)
            if not cont and not es:
                rec["early_stop"] = dict(executed=len(durs), planned=attempts, reason="intento sin completar; sesion terminada")
            if not cont or es:
                break
        rec["monitor"] = mon.stop(); mon = None
        s.close()
        rec["durations_s"] = durs
        rec["turns_inserted_by_load"] = admin.execute("SELECT count(*) FROM help_turns").fetchone()[0]
        _summ(rec, durs, results, t_max, config.HARD_LIMIT_STARVATION)
        for r in set(results):
            if r != "SIN_COMPLETAR" and not (r or "").startswith("DEFERRED("):
                rec["failures"].append(f"result_mismatch:E8a devolvio {r} bajo carga (se esperaba DEFERRED)")
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-1500:]
    finally:
        if mon:
            try: rec["monitor"] = mon.stop()
            except Exception as e: rec["inconclusive"].append(f"monitor: {e}")
        if load:
            rec["pgbench"] = load.stop()
            try: _drain(admin)
            except Exception as e: rec["inconclusive"].append(f"no se pudo drenar la carga: {e}")
        admin.close()
    rec["server_deadlocks"] = run_.log.count_deadlocks(off)
    if rec["server_deadlocks"]: rec["failures"].append(f"deadlock:{rec['server_deadlocks']} en el log del servidor")
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    writer.write(rec)
    return rec


def run_c3(run_, W, attempts, writer, outdir, t_max=config.T_MAX_STARVATION):
    rec = dict(kind="starvation", scenario="STARV-C3", order=f"W={W}", W=W, attempts_planned=attempts, status=PASS, failures=[], inconclusive=[], sqlstates=[])
    rec["pool_mode"] = POOL_MODE(W)   # S2: direct (local) | session | transaction (Supabase)
    load = None; mon = None
    admin = db.connect(run_.schema, "starv-admin", 60000, role="fixture")
    off = run_.log.offset()
    try:
        with admin.transaction():
            with db.connect(run_.schema, "starv-ddl", 60000, role="owner") as own:   # tablas auxiliares: las crea el propietario
                own.execute("CREATE TABLE IF NOT EXISTS cur_target (target_class uuid)")
                own.execute("CREATE TABLE IF NOT EXISTS starv_students (idx int, student uuid)")
            admin.execute("TRUNCATE cur_target, starv_students")
            x = F.base(admin)
            studs = [F.U() for _ in range(W)]
            classes = [F.U() for _ in range(attempts)]
            asg = {k: F.U() for k in classes}
            with admin.cursor() as cur:
                cur.executemany("INSERT INTO memberships (id, organization_id, role, status) VALUES (%s,%s,'student','active')",
                                [(s, x.org) for s in studs])
                cur.executemany("INSERT INTO starv_students VALUES (%s,%s)", [(i + 1, s) for i, s in enumerate(studs)])
                # 4c: limite de la clase >= W (W inscritos); si no, F1 se bloquearia por cupo excedido
                with cur.copy("COPY classes (id, organization_id, teacher_membership_id, status, seat_base) FROM STDIN") as cp:
                    for k in classes: cp.write_row((k, x.org, x.PM, "archived", W))
                with cur.copy("COPY assignments (id, class_id, status) FROM STDIN") as cp:
                    for k in classes: cp.write_row((asg[k], k, "published"))
                with cur.copy("COPY class_enrollments (id, class_id, student_membership_id, status) FROM STDIN") as cp:
                    for k in classes:
                        for s in studs: cp.write_row((F.U(), k, s, "active"))
            admin.execute("INSERT INTO cur_target VALUES (%s)", (classes[0],))
        script_f1 = _f1_script(x.org, dynamic=True, W=W)
        script_poll = _poll_script(x.org, dynamic=True, W=W)
        _free_pooled(rec)
        load = Load(run_.schema, [("f1", script_f1, W, 2), ("poll", script_poll, 4, 1)], outdir, f"c3_W{W}", W=W)
        rec["load_started"] = True
        s = db.Session(run_.schema, "T1", 60000, guard=False)   # sin guardia: no altera la medicion de tiempos
        def probe_params(c):
            r = c.execute("SELECT t.target_class, a.id, e.id, e.student_membership_id FROM cur_target t "
                          "JOIN assignments a ON a.class_id = t.target_class JOIN class_enrollments e ON e.class_id = t.target_class "
                          "JOIN starv_students ss ON ss.student = e.student_membership_id AND ss.idx = 1").fetchone()
            return r and dict(org=x.org, klass=r[0], assignment=r[1], enrollment=r[2], student=r[3])
        mon = CellMonitor(run_.schema, s.pid, probe_params)
        durs, results = [], []
        for i, k in enumerate(classes):
            admin.execute("UPDATE cur_target SET target_class=%s", (k,))
            _wait(lambda: load.alive() and admin.execute(
                "SELECT 1 FROM conversations v JOIN assignments a ON a.id=v.assignment_id WHERE a.class_id=%s LIMIT 1", (k,)).fetchone(),
                60, f"carga F1 sobre la clase {i}")
            op = C3(teacher=x.PM, klass=k, label_steps=False)
            cont = _attempt(s, op, rec, durs, results)
            es = _early_stop(rec, durs, attempts, t_max, config.HARD_LIMIT_STARVATION)
            if not cont and not es:
                rec["early_stop"] = dict(executed=len(durs), planned=attempts, reason="intento sin completar; sesion terminada")
            if not cont or es:
                break
        rec["monitor"] = mon.stop(); mon = None
        s.close()
        rec["durations_s"] = durs
        rec["load_active_backends"] = admin.execute("SELECT count(*) FROM pg_stat_activity WHERE application_name='pocg_load'").fetchone()[0]
        # v0.3.8 4d (X6, DISENO_v038 §14 C9-7 c3): mientras la clase objetivo sigue archivada (antes de que C3 la active), la
        # sonda F1 recibe ASSIGNMENT_UNAVAILABLE; es el contrato, no un fallo
        _summ(rec, durs, results, t_max, config.HARD_LIMIT_STARVATION, probe_ok=("OK", "ASSIGNMENT_UNAVAILABLE"))
        for r in set(results):
            if r not in ("OK", "SIN_COMPLETAR"):
                rec["failures"].append(f"result_mismatch:C3 devolvio {r} bajo carga (se esperaba OK)")
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-1500:]
    finally:
        if mon:
            try: rec["monitor"] = mon.stop()
            except Exception as e: rec["inconclusive"].append(f"monitor: {e}")
        if load:
            rec["pgbench"] = load.stop()
            try: _drain(admin)
            except Exception as e: rec["inconclusive"].append(f"no se pudo drenar la carga: {e}")
        admin.close()
    rec["server_deadlocks"] = run_.log.count_deadlocks(off)
    if rec["server_deadlocks"]: rec["failures"].append(f"deadlock:{rec['server_deadlocks']} en el log del servidor")
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    writer.write(rec)
    return rec
