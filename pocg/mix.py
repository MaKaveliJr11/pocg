"""Mezcla de operaciones: N horas/minutos con todas las operaciones sobre 200 clases y 2.000 estudiantes,
W sesiones concurrentes. Invariantes V1-V4,V6 comprobadas cada 10 s y al final; 40P01 / 55P03 = fallo."""
import random, threading, time, traceback, uuid, collections
import psycopg
from . import config, db, fixtures as F, verify
from .ops import E8a, C1, C3, C4, C6, C7, C8, B3, B7, F1, TurnTerminator, ArchiveClass, Unenroll, ReadPoll, j_expire_all
J_EXPIRE_EVERY_S = 5.0     # O-1: el job de caducidad corre en su propio hilo/conexion cada 5 s durante la mezcla
from .harness import PASS, FAIL, INCONCLUSIVE

WEIGHTS = [("E8a_s", 8), ("E8a_t", 2), ("C1", 8), ("C3", 6), ("C4", 6), ("C6", 12), ("C7", 12), ("C8", 8), ("B3", 6),
           ("B7", 4), ("F1", 20), ("F7", 8), ("ARCHIVE", 4), ("UNENROLL", 8), ("TURN_END", 6), ("NEWSTU", 3), ("NEWTEA", 1)]
ALLOWED = {
    "E8a": {"ANONYMIZED", "ALREADY_ANONYMIZED", "NOT_FOUND", "NOT_ELIGIBLE"},   # + DEFERRED(*)
    "C1": {"OK", "TEACHER_INVALID"}, "C3": {"OK", "TEACHER_INVALID", "CLASS_INVALID"}, "C4": {"OK", "TEACHER_INVALID"},
    "C6": {"OK", "CODE_INVALID", "ALREADY_ENROLLED"}, "C7": {"OK", "NOT_FOUND", "CLASS_INVALID", "ALREADY_ENROLLED"},
    "C8": {"OK", "NOT_FOUND", "ENROLLMENT_INVALID"}, "B3": {"OK", "INVITATION_INVALID"}, "B7": {"OK", "INVITATION_INVALID"},
    "F1": {"OK", "NOT_FOUND"}, "F7": {"OK"}, "ARCHIVE": {"OK"}, "UNENROLL": {"OK"}, "TURN_END": {"OK", "NOT_RESERVED"},
}


class World:
    def __init__(self, c, rng, n_teachers=20, n_students=2000, n_classes=200):
        self.lock = threading.Lock()
        self.org = F.U()
        c.execute("INSERT INTO organizations VALUES (%s,'active')", (self.org,))
        self.teachers = [F.U() for _ in range(n_teachers)]
        self.students = [F.U() for _ in range(n_students)]
        self.classes, self.asg, self.code = [], {}, {}
        with c.transaction(), c.cursor() as cur:
            cur.executemany("INSERT INTO memberships (id, organization_id, role, status) VALUES (%s,%s,'teacher','active')",
                            [(t, self.org) for t in self.teachers])
            cur.executemany("INSERT INTO memberships (id, organization_id, role, status) VALUES (%s,%s,'student','active')",
                            [(s, self.org) for s in self.students])
            cl, asg, codes = [], [], []
            for i in range(n_classes):
                k = F.U(); self.classes.append(k)
                cl.append((k, self.org, rng.choice(self.teachers), "active" if rng.random() < 0.8 else "archived"))
                a = F.U(); self.asg[k] = a; asg.append((a, k))
                cd = F.U(); self.code[k] = cd; codes.append((cd, k))
            cur.executemany("INSERT INTO classes (id, organization_id, teacher_membership_id, status) VALUES (%s,%s,%s,%s)", cl)
            cur.executemany("INSERT INTO assignments VALUES (%s,%s,'published')", asg)
            cur.executemany("INSERT INTO class_join_codes (id, class_id, status, expires_at) VALUES (%s,%s,'active', now()+interval '1 day')", codes)
            enr = []
            self.actives, self.pendings, self.turn_pairs = [], [], []
            for s in self.students:
                for k in rng.sample(self.classes, rng.choice([0, 0, 1, 1, 2, 3])):
                    st = "active" if rng.random() < 0.85 else "pending"
                    enr.append((F.U(), k, s, st))
                    (self.actives if st == "active" else self.pendings).append((k, s))
            cur.executemany("INSERT INTO class_enrollments (id, class_id, student_membership_id, status) VALUES (%s,%s,%s,%s)", enr)
        self.idle_students = [s for s in self.students[:200]]


def _pick(w, lst, rng):
    with w.lock:
        return rng.choice(lst) if lst else None


def _one_op(w, conn, rng, kind, stats):
    """Ejecuta una operacion de la mezcla. Devuelve (nombre_op, resultado, sqlstate, error)."""
    c = conn
    def run(op):
        out = op.run_all(c)
        return out
    if kind == "E8a_s":
        m = _pick(w, w.idle_students, rng) if rng.random() < 0.5 else _pick(w, w.students, rng)
        o = E8a(member=m, label_steps=False); return o.name, run(o)
    if kind == "E8a_t":
        o = E8a(member=_pick(w, w.teachers, rng), label_steps=False); return o.name, run(o)
    if kind == "C1":
        o = C1(org=w.org, teacher=_pick(w, w.teachers, rng), label_steps=False)
        out = run(o)
        return o.name, out
    if kind in ("C3", "C4", "ARCHIVE"):
        k = _pick(w, w.classes, rng)
        t = c.execute("SELECT teacher_membership_id FROM classes WHERE id=%s", (k,)).fetchone()[0]
        if kind == "C3": o = C3(teacher=t, klass=k, label_steps=False)
        elif kind == "C4": o = C4(klass=k, new_teacher=_pick(w, w.teachers, rng), label_steps=False)
        else: o = ArchiveClass(teacher=t, klass=k, label_steps=False)
        return o.name, run(o)
    if kind in ("C6", "C7", "B3"):
        k, s = _pick(w, w.classes, rng), _pick(w, w.students, rng)
        if kind == "C6": o = C6(student=s, klass=k, code=w.code[k], label_steps=False)
        elif kind == "C7": o = C7(student=s, klass=k, label_steps=False)
        else:
            inv = F.U()
            c.execute("INSERT INTO invitations (id, class_id, membership_id, status) VALUES (%s,%s,%s,'pending')", (inv, k, s))
            o = B3(org=w.org, student=s, klass=k, invitation=inv, label_steps=False)
        out = run(o)
        if out["result"] == "OK":
            with w.lock:
                (w.pendings if kind == "C6" else w.actives).append((k, s))
        return o.name, out
    if kind == "C8":
        with w.lock:
            pr = w.pendings.pop(rng.randrange(len(w.pendings))) if w.pendings else None
        if not pr: return "C8", dict(result="SKIP", sqlstate=None, error=None)
        k, s = pr
        e = c.execute("SELECT id FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", (k, s)).fetchone()
        if not e: return "C8", dict(result="SKIP", sqlstate=None, error=None)
        o = C8(student=s, klass=k, enrollment=e[0], label_steps=False); out = run(o)
        if out["result"] == "OK":
            with w.lock: w.actives.append((k, s))
        return o.name, out
    if kind == "B7":
        s, prof, inv = F.U(), F.U(), F.U(); k = _pick(w, w.classes, rng)
        with c.transaction():
            c.execute("INSERT INTO profiles VALUES (%s,'pending')", (prof,))
            c.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'student','suspended')", (s, w.org, prof))
            c.execute("INSERT INTO invitations (id, class_id, membership_id, status) VALUES (%s,%s,%s,'pending')", (inv, k, s))
        o = B7(profile=prof, student=s, klass=k, invitation=inv, label_steps=False); out = run(o)
        if out["result"] == "OK":
            with w.lock: w.actives.append((k, s)); w.students.append(s)
        return o.name, out
    if kind in ("F1", "F7", "UNENROLL"):
        pr = _pick(w, w.actives, rng)
        if not pr: return kind, dict(result="SKIP", sqlstate=None, error=None)
        k, s = pr
        e = c.execute("SELECT id FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", (k, s)).fetchone()
        if not e: return kind, dict(result="SKIP", sqlstate=None, error=None)
        if kind == "F1":
            o = F1(org=w.org, student=s, klass=k, assignment=w.asg[k], enrollment=e[0], label_steps=False)
        elif kind == "F7": o = ReadPoll(student=s, klass=k, label_steps=False)
        else: o = Unenroll(student=s, klass=k, enrollment=e[0], label_steps=False)
        out = run(o)
        if kind == "F1" and out["result"] == "OK":
            with w.lock: w.turn_pairs.append((w.asg[k], s))
        return o.name, out
    if kind == "TURN_END":
        pr = _pick(w, w.turn_pairs, rng)
        if not pr: return "TURN_END", dict(result="SKIP", sqlstate=None, error=None)
        r = c.execute("SELECT h.id, h.conversation_id FROM help_turns h JOIN conversations v ON v.id=h.conversation_id "
                      "WHERE v.assignment_id=%s AND v.student_membership_id=%s AND h.status='reserved' LIMIT 1", pr).fetchone()
        if not r: return "TURN_END", dict(result="SKIP", sqlstate=None, error=None)
        o = TurnTerminator(conversation=r[1], turn=r[0], label_steps=False); return o.name, run(o)
    if kind in ("NEWSTU", "NEWTEA"):
        m = F.U()
        c.execute("INSERT INTO memberships (id, organization_id, role, status) VALUES (%s,%s,%s,'active')",
                  (m, w.org, "student" if kind == "NEWSTU" else "teacher"))
        with w.lock:
            (w.students if kind == "NEWSTU" else w.teachers).append(m)
            if kind == "NEWSTU": w.idle_students.append(m)
        return kind, dict(result="OK", sqlstate=None, error=None)
    raise ValueError(kind)


def run_mix(run_, rig_schema, seed, run_idx, seconds, writer, workers=16):
    rng0 = random.Random(f"{seed}:mix:{run_idx}")
    out = dict(kind="mix", run_index=run_idx, seed=seed, seconds=seconds, workers=workers, status=PASS, failures=[],
               inconclusive=[], counts={}, sqlstates={}, errors=[], v_checks=[])
    admin = db.connect(rig_schema, "mix-admin", 60000)
    stop = threading.Event()
    counts = collections.Counter(); sqls = collections.Counter(); errs = []; lock = threading.Lock()
    try:
        w = World(admin, rng0)
        names, wts = zip(*WEIGHTS)

        def worker(i):
            rng = random.Random(f"{seed}:mix:{run_idx}:{i}")
            from . import ops as OPS
            conn = db.connect(rig_schema, f"mix-w{i}", config.LOCK_TIMEOUT_DET_MS, guard=(OPS.MECH == "advisory"))
            try:
                while not stop.is_set():
                    kind = rng.choices(names, wts)[0]
                    try:
                        name, o = _one_op(w, conn, rng, kind, None)
                    except psycopg.Error as e:       # error fuera de Op (fixtures/lecturas auxiliares)
                        with lock:
                            sqls[e.sqlstate] += 1; errs.append(f"aux {kind}: {e.sqlstate} {str(e)[:120]}")
                        try: conn.execute("ROLLBACK")
                        except Exception: pass
                        continue
                    res = o["result"]
                    with lock:
                        counts[(name, res)] += 1
                        if o.get("sqlstate"):
                            sqls[o["sqlstate"]] += 1
                            if len(errs) < 50: errs.append(f"{name}: {o['sqlstate']} {o.get('error')}")
                        if res not in ("SKIP",) and name in ALLOWED and not o.get("sqlstate"):
                            if not (res in ALLOWED[name] or (name == "E8a" and res.startswith("DEFERRED("))):
                                errs.append(f"resultado inesperado {name}: {res}")
                                counts[("UNEXPECTED", f"{name}:{res}")] += 1
            except Exception as e:
                with lock: errs.append("HARNESS " + traceback.format_exc()[-600:]); counts[("HARNESS_ERROR", type(e).__name__)] += 1
            finally:
                conn.close()

        def jworker():
            conn = db.connect(rig_schema, "mix-j-expire", config.LOCK_TIMEOUT_DET_MS)
            try:
                while not stop.wait(J_EXPIRE_EVERY_S):
                    try:
                        n = j_expire_all(conn)
                        with lock: counts[("J_EXPIRE", "expired_turns")] += n; counts[("J_EXPIRE", "runs")] += 1
                    except psycopg.Error as e:
                        with lock: sqls[e.sqlstate] += 1; errs.append(f"J_EXPIRE: {e.sqlstate} {str(e)[:120]}")
                        try: conn.execute("ROLLBACK")
                        except Exception: pass
            except Exception as e:
                with lock: errs.append("HARNESS J " + traceback.format_exc()[-600:]); counts[("HARNESS_ERROR", type(e).__name__)] += 1
            finally:
                conn.close()

        threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(workers)]
        threads.append(threading.Thread(target=jworker, daemon=True))
        t0 = time.monotonic()
        for t in threads: t.start()
        monitor = db.connect(rig_schema, "mix-monitor", 60000)
        next_check = t0 + 10
        while time.monotonic() - t0 < seconds:
            time.sleep(0.25)
            if time.monotonic() >= next_check:
                next_check += 10
                v = verify.run_v(monitor, org=None)
                rec = dict(kind="mix_tick", run_index=run_idx, t=time.monotonic() - t0, v=verify.v_summary(v), v3_split=verify.v3_split(monitor),
                           ops=sum(counts.values()), sqlstates=dict(sqls))
                writer.write(rec); out["v_checks"].append(rec["v"])
                if not verify.v_clean(v): out["failures"].append(f"invariant:V durante la mezcla {rec['v']}")
        stop.set()
        for t in threads: t.join(timeout=120)
        # conexiones colgadas?
        if any(t.is_alive() for t in threads):
            out["inconclusive"].append("hilos de la mezcla no terminaron (posible bloqueo prolongado)")
        # J-expire: pendientes al parar (vencidos aun 'reserved', p. ej. saltados por SKIP LOCKED) y recuperacion con una pasada final
        out["j_backlog_at_stop"] = monitor.execute("SELECT count(*) FROM help_turns WHERE status='reserved' AND expires_at <= now()").fetchone()[0]
        out["j_final_run"] = j_expire_all(monitor)
        out["j_backlog_after_final_run"] = monitor.execute("SELECT count(*) FROM help_turns WHERE status='reserved' AND expires_at <= now()").fetchone()[0]
        if out["j_backlog_after_final_run"]:
            out["failures"].append(f"j_expire:quedan {out['j_backlog_after_final_run']} turnos vencidos sin expirar tras la pasada final")
        v = verify.run_v(monitor, org=None)
        out["v_final"] = verify.v_summary(v)
        out["v3_split_final"] = verify.v3_split(monitor)
        if not verify.v_clean(v): out["failures"].append(f"invariant:V final {out['v_final']}")
        monitor.close()
        out["elapsed_s"] = time.monotonic() - t0
    except Exception as e:
        out["inconclusive"].append(f"{type(e).__name__}: {e}"); out["traceback"] = traceback.format_exc()[-1500:]
    finally:
        stop.set()
        try: admin.close()
        except Exception: pass
    out["counts"] = {f"{k[0]}|{k[1]}": v for k, v in sorted(counts.items(), key=lambda kv: str(kv[0]))}
    out["sqlstates"] = dict(sqls); out["errors"] = errs[:50]
    out["total_ops"] = sum(counts.values())
    if sqls.get("40P01"): out["failures"].append(f"deadlock:{sqls['40P01']} x 40P01")
    if sqls.get("55P03"): out["failures"].append(f"lock_timeout:{sqls['55P03']} x 55P03")
    for k, v in counts.items():
        if k[0] == "UNEXPECTED": out["failures"].append(f"result_mismatch:{k[1]} x{v}")
        if k[0] == "HARNESS_ERROR": out["inconclusive"].append(f"{k[1]} x{v}")
    other = {k: v for k, v in sqls.items() if k not in ("40P01", "55P03")}
    if other: out["failures"].append(f"unexpected_sqlstate:{other}")
    out["status"] = INCONCLUSIVE if out["inconclusive"] else (FAIL if out["failures"] else PASS)
    writer.write(out)
    return out
