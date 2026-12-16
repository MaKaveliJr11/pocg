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
from .ops import E8a, C3
from . import ops as OPS

PGBENCH = os.path.join(config.PGBIN, "pgbench")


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
        locks = (f"SELECT pg_advisory_xact_lock_shared(1, pocg_akey({o}::uuid));\n"
                 f"SELECT pg_advisory_xact_lock_shared(3, pocg_akey({s}::uuid));\n"
                 f"SELECT pg_advisory_xact_lock_shared(4, pocg_akey({k}::uuid));\n"
                 f"SELECT pg_advisory_xact_lock_shared(5, pocg_akey({t}::uuid));\n"
                 f"SELECT pg_advisory_xact_lock_shared(7, pocg_akey({e}::uuid));\n")
        r8 = (f"SELECT pg_advisory_xact_lock(8, pocg_akey({conv}));\n"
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
        f"INSERT INTO help_turns (id, conversation_id, status, expires_at) SELECT gen_random_uuid(), id, 'reserved', now() + interval '10 minutes' FROM conversations WHERE assignment_id = {t} AND student_membership_id = {s};\n"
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
        body = (f"SELECT pg_advisory_xact_lock_shared(3, pocg_akey({s}::uuid));\n"
                f"SELECT pg_advisory_xact_lock_shared(4, pocg_akey({k}::uuid));\n")
    else:
        body = ((f"SELECT id FROM organizations WHERE id = '{org}' FOR SHARE;\n" if OPS.MECH == "gate" else "") +
                f"SELECT id FROM memberships WHERE id = {s} FOR SHARE;\nSELECT id FROM classes WHERE id = {k} FOR SHARE;\n")
    return head + "BEGIN;\n" + body + "COMMIT;\n\\sleep 2 s\n"


class Load:
    def __init__(self, schema, scripts, outdir, tag):
        self.procs, self.files = [], []
        env = dict(os.environ, PGOPTIONS=f"-c search_path={schema} -c lock_timeout=60000", PGAPPNAME="pocg_load")
        base = [PGBENCH, "-n", "-h", "127.0.0.1", "-p", "54329", "-U", "pocg_test", "pocg"]
        for i, (name, script, clients, jobs) in enumerate(scripts):
            path = os.path.join(outdir, f"{tag}_{name}.sql")
            open(path, "w").write(script)
            self.files.append(path)
            cmd = base[:-1] + ["-c", str(clients), "-j", str(jobs), "-T", "7200", "-f", path, "pocg"]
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
    admin.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name='pocg_load'")
    _wait(lambda: admin.execute("SELECT count(*) FROM pg_stat_activity WHERE application_name='pocg_load'").fetchone()[0] == 0, 30, "drenar carga")


def _wait(fn, timeout, what):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if fn(): return True
        time.sleep(0.01)
    raise RuntimeError(f"timeout esperando: {what}")


def _summ(rec, durs, results, t_max, hard):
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
    load = None
    admin = db.connect(run_.schema, "starv-admin", 60000)
    off = run_.log.offset()
    try:
        with admin.transaction():
            x = F.base(admin)
            E = F.add_enrollment(admin, x, x.S1, x.K1, "active")
        script_f1 = _f1_script(x.org, x.S1, x.K1, x.T1, E)
        script_poll = _poll_script(x.org, x.S1, x.K1)
        load = Load(run_.schema, [("f1", script_f1, W, 2), ("poll", script_poll, 4, 1)], outdir, f"e8a_W{W}")
        _wait(lambda: load.alive() and admin.execute("SELECT count(*) FROM help_turns").fetchone()[0] > 20, 60, "carga F1 activa")
        rec["load_active_backends"] = admin.execute("SELECT count(*) FROM pg_stat_activity WHERE application_name='pocg_load'").fetchone()[0]
        s = db.Session(run_.schema, "T1", 60000)
        durs, results = [], []
        for i in range(attempts):
            op = E8a(member=x.S1, label_steps=False)
            cont = _attempt(s, op, rec, durs, results)
            es = _early_stop(rec, durs, attempts, t_max, config.HARD_LIMIT_STARVATION)
            if not cont and not es:
                rec["early_stop"] = dict(executed=len(durs), planned=attempts, reason="intento sin completar; sesion terminada")
            if not cont or es:
                break
        s.close()
        rec["turns_inserted_by_load"] = admin.execute("SELECT count(*) FROM help_turns").fetchone()[0]
        _summ(rec, durs, results, t_max, config.HARD_LIMIT_STARVATION)
        for r in set(results):
            if r != "SIN_COMPLETAR" and not (r or "").startswith("DEFERRED("):
                rec["failures"].append(f"result_mismatch:E8a devolvio {r} bajo carga (se esperaba DEFERRED)")
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-1500:]
    finally:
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
    load = None
    admin = db.connect(run_.schema, "starv-admin", 60000)
    off = run_.log.offset()
    try:
        with admin.transaction():
            admin.execute("CREATE TABLE IF NOT EXISTS cur_target (target_class uuid)")
            admin.execute("CREATE TABLE IF NOT EXISTS starv_students (idx int, student uuid)")
            admin.execute("TRUNCATE cur_target, starv_students")
            x = F.base(admin)
            studs = [F.U() for _ in range(W)]
            classes = [F.U() for _ in range(attempts)]
            asg = {k: F.U() for k in classes}
            with admin.cursor() as cur:
                cur.executemany("INSERT INTO memberships (id, organization_id, role, status) VALUES (%s,%s,'student','active')",
                                [(s, x.org) for s in studs])
                cur.executemany("INSERT INTO starv_students VALUES (%s,%s)", [(i + 1, s) for i, s in enumerate(studs)])
                with cur.copy("COPY classes (id, organization_id, teacher_membership_id, status) FROM STDIN") as cp:
                    for k in classes: cp.write_row((k, x.org, x.PM, "archived"))
                with cur.copy("COPY assignments (id, class_id, status) FROM STDIN") as cp:
                    for k in classes: cp.write_row((asg[k], k, "published"))
                with cur.copy("COPY class_enrollments (id, class_id, student_membership_id, status) FROM STDIN") as cp:
                    for k in classes:
                        for s in studs: cp.write_row((F.U(), k, s, "active"))
            admin.execute("INSERT INTO cur_target VALUES (%s)", (classes[0],))
        script_f1 = _f1_script(x.org, dynamic=True, W=W)
        script_poll = _poll_script(x.org, dynamic=True, W=W)
        load = Load(run_.schema, [("f1", script_f1, W, 2), ("poll", script_poll, 4, 1)], outdir, f"c3_W{W}")
        rec["load_started"] = True
        s = db.Session(run_.schema, "T1", 60000)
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
        s.close()
        rec["load_active_backends"] = admin.execute("SELECT count(*) FROM pg_stat_activity WHERE application_name='pocg_load'").fetchone()[0]
        _summ(rec, durs, results, t_max, config.HARD_LIMIT_STARVATION)
        for r in set(results):
            if r not in ("OK", "SIN_COMPLETAR"):
                rec["failures"].append(f"result_mismatch:C3 devolvio {r} bajo carga (se esperaba OK)")
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-1500:]
    finally:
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
