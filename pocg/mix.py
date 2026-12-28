"""Mezcla de operaciones: N horas/minutos con todas las operaciones sobre 200 clases y 2.000 estudiantes,
W sesiones concurrentes. Invariantes V1-V4,V6,V7 comprobadas cada 10 s y al final; 40P01 / 55P03 = fallo.
v0.3.6: altas y reactivaciones de membresia con M1 (K-2), nunca INSERT directos desde la sesion con guardia; los datos
auxiliares de cada operacion (invitaciones, perfiles) se crean por una conexion de datos SIN guardia. A-1: precondicion de
estado limpio antes de lanzar los trabajadores (si no, INVALID_HARNESS). A-2: comprobacion final contra el instante de
referencia de la pasada final de J-expire, con evidencia por turno."""
import os, random, threading, time, traceback, uuid, collections
import psycopg
from . import config, db, fixtures as F, verify
from .ops import RevokeInvitation, RevokeCode, AddSeats, CancelSeats, CancelPending, B5, E8a, C1, C3, C4, C6, C7, C8, B3, B7, F1, M1, TurnTerminator, ArchiveClass, Unenroll, ReadPoll, j_expire_all, j_expire_all_ref
J_EXPIRE_EVERY_S = 5.0     # O-1: el job de caducidad corre en su propio hilo/conexion cada 5 s durante la mezcla
from .harness import PASS, FAIL, INCONCLUSIVE, INVALID_HARNESS

WEIGHTS = [("E8a_s", 8), ("E8a_t", 2), ("C1", 8), ("C3", 6), ("C4", 6), ("C6", 12), ("C7", 12), ("C8", 8), ("B3", 6),
           ("B7", 4), ("F1", 20), ("F7", 8), ("ARCHIVE", 4), ("UNENROLL", 8), ("TURN_END", 6), ("M1_new", 3), ("M1_rejoin", 3), ("M1_class", 2),
           ("REVOKE_INV", 2), ("REVOKE_CODE", 1),   # v0.3.8 DA-2/DA-5: revocaciones con baja frecuencia (DISENO_v038 §15)
           ("ADD_SEATS", 2), ("CANCEL_SEATS", 1), ("CANCEL_PENDING", 3), ("B5", 2)]   # v0.3.8 4c (ENMIENDA E3, E4, E6)
ALLOWED = {
    "E8a": {"ANONYMIZED", "ALREADY_ANONYMIZED", "NOT_FOUND", "NOT_ELIGIBLE"},   # + DEFERRED(*)
    # v0.3.8 4d (H25, H26): C3/ARCHIVE con FORBIDDEN e INVALID_STATE_TRANSITION (sin OK vacio); C4 con ALREADY_ASSIGNED (I)
    "C1": {"OK", "TEACHER_INVALID"}, "C3": {"OK", "TEACHER_INVALID", "FORBIDDEN", "INVALID_STATE_TRANSITION"},
    "C4": {"OK", "TEACHER_INVALID", "ALREADY_ASSIGNED"},
    # v0.3.7 (docs/DECISIONES_v037.md D1-D4, D7, H12): resultados explicitos de reinscripcion; UNENROLL nunca OK sin transicion.
    # NOT_FOUND no se admite en UNENROLL ni en TURN_END: la mezcla solo les pasa pares coherentes (seria un defecto).
    # v0.3.8 4c (ENMIENDA E2): toda alta o reactivacion de inscripcion puede encontrar la clase llena -> ENTITLEMENT_LIMIT
    "C6": {"OK", "CODE_INVALID", "ALREADY_ENROLLED", "ALREADY_PENDING", "REACTIVATED_PENDING", "ENTITLEMENT_LIMIT"},
    "C7": {"OK", "NOT_FOUND", "CLASS_ARCHIVED", "ALREADY_ENROLLED", "ALREADY_PENDING", "REACTIVATED", "ENTITLEMENT_LIMIT"},   # 4d H24
    "C8": {"OK", "NOT_FOUND", "INVALID_STATE_TRANSITION"},   # v0.3.8 R-2
    "B3": {"OK", "INVITATION_INVALID", "ALREADY_ENROLLED", "PROMOTED", "REACTIVATED", "ENTITLEMENT_LIMIT"},
    "B7": {"OK", "INVITATION_INVALID", "PROMOTED", "REACTIVATED", "ENTITLEMENT_LIMIT"},   # v0.3.8: ALREADY_ENROLLED ya no es alcanzable (V14)
    # v0.3.8 4d (X4, X6, X5): F1 rechaza la clase archivada y bloquea por cupo excedido; TURN_END sin NOT_RESERVED
    "F1": {"OK", "NOT_FOUND", "ASSIGNMENT_UNAVAILABLE", "ENTITLEMENT_LIMIT"}, "F7": {"OK"},
    "ARCHIVE": {"OK", "FORBIDDEN", "INVALID_STATE_TRANSITION", "TEACHER_INVALID"}, "UNENROLL": {"OK", "INVALID_STATE_TRANSITION"},
    "TURN_END": {"OK", "ALREADY_COMMITTED", "TURN_EXPIRED"},
    "M1": {"CREATED", "REACTIVATED", "ALREADY_MEMBER", "CLASS_INVALID", "ENTITLEMENT_LIMIT"},
    "ADD_SEATS": {"OK", "CLASS_INVALID"}, "CANCEL_SEATS": {"OK", "INVALID_STATE_TRANSITION"},
    "CANCEL_PENDING": {"OK", "INVALID_STATE_TRANSITION"}, "B5": {"OK"},
    "REVOKE_INV": {"OK", "INVALID_STATE_TRANSITION"},
    "REVOKE_CODE": {"OK", "INVALID_STATE_TRANSITION"},   # v0.3.8 DA-5: un codigo revocado da CODE_INVALID en C6   # v0.3.8: revoca invitaciones recientes (puede llegar tarde: ya aceptada)
}
M1_ENROLL = {"CREATED", "REACTIVATED", "PROMOTED", "ALREADY_ENROLLED", "ALREADY_PENDING"}


def _allowed(name, res):
    if name == "E8a" and res.startswith("DEFERRED("):
        return True
    if name == "M1" and "/" in res:                    # D4: "MEMBRESIA/INSCRIPCION"
        m, e = res.split("/", 1)
        return m in ALLOWED["M1"] and e in M1_ENROLL
    return res in ALLOWED.get(name, ())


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
            # v0.3.8: C6 identifica al actor por su perfil (DISENO_v038 §7), asi que cada estudiante tiene un perfil active
            self.prof_of = {s: F.U() for s in self.students}
            cur.executemany("INSERT INTO profiles VALUES (%s,'active')", [(p,) for p in self.prof_of.values()])
            cur.executemany("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'student','active')",
                            [(s, self.org, self.prof_of[s]) for s in self.students])
            cl, asg, codes = [], [], []
            for i in range(n_classes):
                k = F.U(); self.classes.append(k)
                cl.append((k, self.org, rng.choice(self.teachers), "active" if rng.random() < 0.8 else "archived"))
                a = F.U(); self.asg[k] = a; asg.append((a, k))
                cd = F.U(); self.code[k] = cd
                codes.append((cd, k, None if rng.random() < 0.7 else rng.randint(1, 5)))   # v0.3.8 §8: 70 % NULL, 30 % 1..5
            cur.executemany("INSERT INTO classes (id, organization_id, teacher_membership_id, status) VALUES (%s,%s,%s,%s)", cl)
            cur.executemany("INSERT INTO assignments VALUES (%s,%s,'published')", asg)
            cur.executemany("INSERT INTO class_join_codes (id, class_id, status, expires_at, max_uses) VALUES (%s,%s,'active', now()+interval '1 day', %s)", codes)
            enr = []
            self.actives, self.pendings, self.turn_pairs = [], [], []
            for s in self.students:
                for k in rng.sample(self.classes, rng.choice([0, 0, 1, 1, 2, 3])):
                    st = "active" if rng.random() < 0.85 else "pending"
                    enr.append((F.U(), k, s, st))
                    (self.actives if st == "active" else self.pendings).append((k, s))
            cur.executemany("INSERT INTO class_enrollments (id, class_id, student_membership_id, status) VALUES (%s,%s,%s,%s)", enr)
            # v0.3.8 4c: limites pequenos para que haya clases llenas; nunca por debajo del recuento sembrado (V11 limpia)
            cur.executemany("UPDATE classes SET seat_base = GREATEST(%s, (SELECT count(*) FROM class_enrollments e "
                            "WHERE e.class_id = classes.id AND e.status IN ('pending','active'))) WHERE id=%s",
                            [(rng.choice([5, 10, 20, 25]), k) for k in self.classes])
        self.idle_students = [s for s in self.students[:200]]
        self.removed = []          # v0.3.7: pares (clase, estudiante) retirados por UNENROLL (candidatos a reinscripcion)
        self.invs = []             # v0.3.8: invitaciones creadas por B3/B7 (candidatas a REVOKE_INV)
        self.packs = []            # v0.3.8 4c: paquetes creados por ADD_SEATS (candidatos a CANCEL_SEATS)
        # K-2: usuarios con perfil para M1 (altas, reingresos, reactivaciones): 300 alumnos activos con perfil y 100
        # membresias retiradas SIN anonimizar (reactivables). (organizacion, perfil) -> se elige al azar en M1_rejoin.
        self.profiled = []
        with c.transaction(), c.cursor() as cur:
            for s in self.students[200:500]:
                pf = F.U(); cur.execute("INSERT INTO profiles VALUES (%s,'active')", (pf,))
                cur.execute("UPDATE memberships SET user_id=%s WHERE id=%s", (pf, s)); self.profiled.append(pf)
            for _ in range(100):
                pf, m = F.U(), F.U()
                cur.execute("INSERT INTO profiles VALUES (%s,'active')", (pf,))
                cur.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'student','removed')",
                            (m, self.org, pf))
                self.profiled.append(pf)


def _pick(w, lst, rng):
    with w.lock:
        return rng.choice(lst) if lst else None


def _one_op(w, conn, rng, kind, stats, fx=None):
    """Ejecuta una operacion de la mezcla. Devuelve (nombre_op, resultado, sqlstate, error).
    `conn`: sesion de operaciones (con guardia en advisory). `fx`: conexion de datos auxiliares SIN guardia (invitaciones,
    perfiles); lecturas auxiliares por `conn`."""
    c = conn
    fx = fx or conn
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
        pr = _pick(w, w.removed, rng) if rng.random() < 0.3 else None      # v0.3.7: reinscripcion de pares retirados
        k, s = pr if pr else (_pick(w, w.classes, rng), _pick(w, w.students, rng))
        if kind == "C6": o = C6(profile=w.prof_of.get(s), student=s, klass=k, code=w.code[k], label_steps=False)
        elif kind == "C7": o = C7(student=s, klass=k, label_steps=False)
        else:
            inv = F.U()
            fx.execute("INSERT INTO invitations (id, class_id, membership_id, status, expires_at) VALUES (%s,%s,%s,'pending', now() + interval '1 day')", (inv, k, s))
            with w.lock: w.invs.append(inv)
            o = B3(org=w.org, student=s, klass=k, invitation=inv, label_steps=False)
        out = run(o)
        if out["result"] in ("OK", "REACTIVATED", "REACTIVATED_PENDING", "PROMOTED"):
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
    if kind == "REVOKE_CODE":
        k = _pick(w, w.classes, rng)
        o = RevokeCode(code=w.code[k], label_steps=False)
        return o.name, run(o)
    if kind == "ADD_SEATS":                                   # v0.3.8 4c: la mitad vence a los pocos segundos (E3)
        k = _pick(w, w.classes, rng)
        exp = None if rng.random() < 0.5 else c.execute("SELECT clock_timestamp() + %s * interval '1 second'",
                                                         (rng.randint(1, 20),)).fetchone()[0]
        o = AddSeats(klass=k, seats=rng.choice([5, 10, 20]), expires_at=exp, label_steps=False); out = run(o)
        if out["result"] == "OK":
            with w.lock: w.packs.append(o.pack_id)
        return o.name, out
    if kind == "CANCEL_SEATS":
        pk = _pick(w, w.packs, rng)
        if not pk: return "CANCEL_SEATS", dict(result="SKIP", sqlstate=None, error=None)
        o = CancelSeats(pack=pk, label_steps=False); return o.name, run(o)
    if kind == "CANCEL_PENDING":
        pr = _pick(w, w.pendings, rng)
        if not pr: return "CANCEL_PENDING", dict(result="SKIP", sqlstate=None, error=None)
        e = c.execute("SELECT id FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", pr).fetchone()
        if not e: return "CANCEL_PENDING", dict(result="SKIP", sqlstate=None, error=None)
        o = CancelPending(enrollment=e[0], label_steps=False); out = run(o)
        if out["result"] == "OK":
            with w.lock: w.removed.append(pr)
        return o.name, out
    if kind == "B5":
        o = B5(org=w.org, profile=F.U(), new_id=F.U(), label_steps=False); return o.name, run(o)
    if kind == "REVOKE_INV":
        inv = _pick(w, w.invs, rng)
        if not inv: return "REVOKE_INV", dict(result="SKIP", sqlstate=None, error=None)
        o = RevokeInvitation(invitation=inv, label_steps=False)
        return o.name, run(o)
    if kind == "B7":
        s, prof, inv = F.U(), F.U(), F.U(); k = _pick(w, w.classes, rng)
        with fx.transaction():   # B5 (no modelada) crea la cuenta aprovisionada: datos auxiliares
            fx.execute("INSERT INTO profiles VALUES (%s,'provisioned')", (prof,))   # v0.3.8 X1 (antes 'pending' + 'suspended')
            fx.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'student','pending')", (s, w.org, prof))
            fx.execute("INSERT INTO invitations (id, class_id, membership_id, status, expires_at) VALUES (%s,%s,%s,'pending', now() + interval '1 day')", (inv, k, s))
        with w.lock: w.invs.append(inv)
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
        if kind == "UNENROLL" and out["result"] == "OK":
            with w.lock: w.removed.append((k, s))
        return o.name, out
    if kind == "TURN_END":
        pr = _pick(w, w.turn_pairs, rng)
        if not pr: return "TURN_END", dict(result="SKIP", sqlstate=None, error=None)
        r = c.execute("SELECT h.id, h.conversation_id FROM help_turns h JOIN conversations v ON v.id=h.conversation_id "
                      "WHERE v.assignment_id=%s AND v.student_membership_id=%s AND h.status='reserved' LIMIT 1", pr).fetchone()
        if not r: return "TURN_END", dict(result="SKIP", sqlstate=None, error=None)
        o = TurnTerminator(conversation=r[1], turn=r[0], label_steps=False); return o.name, run(o)
    if kind in ("M1_new", "M1_rejoin", "M1_class"):
        if kind == "M1_rejoin":
            pf = _pick(w, w.profiled, rng)
            if not pf: return "M1", dict(result="SKIP", sqlstate=None, error=None)
            role = "student"
        else:
            pf = F.U(); fx.execute("INSERT INTO profiles VALUES (%s,'active')", (pf,))
            role = "teacher" if (kind == "M1_new" and rng.random() < 0.25) else "student"
        kw = dict(org=w.org, profile=pf, new_id=F.U(), role=role, label_steps=False)
        if kind == "M1_class":
            kw["klass"] = _pick(w, w.classes, rng)
        o = M1(**kw); out = run(o)
        if out["result"].split("/")[0] in ("CREATED", "REACTIVATED", "ALREADY_MEMBER"):
            mid = o.member_id
            with w.lock:
                if role == "teacher": w.teachers.append(mid)
                else:
                    w.students.append(mid); w.idle_students.append(mid)
                    if kind != "M1_rejoin": w.profiled.append(pf)
                    if kind == "M1_class" and o.enrollment_result in ("CREATED", "REACTIVATED", "PROMOTED"): w.actives.append((kw["klass"], mid))
        return o.name, out
    raise ValueError(kind)


_NOT_APP = ("J_EXPIRE", "UNEXPECTED", "HARNESS_ERROR")

LONG_WAIT_S = float(os.environ.get("POCG_DIAG_LONG_WAIT_S", "3.0"))   # diagnostico: esperas de bloqueo que se registran
SLOW_OP_S = float(os.environ.get("POCG_DIAG_SLOW_OP_S", "5.0"))     # diagnostico: operaciones lentas vistas por el cliente
_WAITS_SQL = ("SELECT pid, application_name, query_start, round(extract(epoch FROM clock_timestamp() - query_start)::numeric, 2)::float, "
              "wait_event_type, wait_event, left(query, 400), pg_blocking_pids(pid) FROM pg_stat_activity "
              "WHERE wait_event_type = 'Lock' AND datname = current_database() AND clock_timestamp() - query_start > %s * interval '1 second'")
_HOLDER_SQL = ("SELECT a.pid, a.application_name, a.state, round(extract(epoch FROM clock_timestamp() - a.xact_start)::numeric, 2)::float, "
               "round(extract(epoch FROM clock_timestamp() - a.state_change)::numeric, 2)::float, a.wait_event_type, a.wait_event, "
               "left(a.query, 400), pg_blocking_pids(a.pid), "
               "(SELECT json_agg(json_build_object('t', l.locktype, 'm', l.mode, 'g', l.granted, 'rel', l.relation::regclass::text, "
               "'c', l.classid, 'o', l.objid, 's', l.objsubid)) FROM pg_locks l WHERE l.pid = a.pid AND l.locktype <> 'virtualxid') "
               "FROM pg_stat_activity a WHERE a.pid = %s")


def _units(counts):
    """H13: magnitudes del contador de la mezcla por unidad. `counts` usa claves (nombre, resultado)."""
    app = sum(v for k, v in counts.items() if k[0] not in _NOT_APP and k[1] != "SKIP")
    skips = sum(v for k, v in counts.items() if k[0] not in _NOT_APP and k[1] == "SKIP")
    jr = counts.get(("J_EXPIRE", "runs"), 0); jt = counts.get(("J_EXPIRE", "expired_turns"), 0)
    unexp = sum(v for k, v in counts.items() if k[0] == "UNEXPECTED"); herr = sum(v for k, v in counts.items() if k[0] == "HARNESS_ERROR")
    raw = sum(counts.values())
    return dict(app_ops=app, app_skips=skips, j_expire_runs=jr, j_expired_turns=jt, unexpected_results=unexp, harness_errors=herr,
                counter_reconciliation=dict(sum_of_all_counter_entries=raw, app_ops_plus_skips_plus_j_runs_plus_j_turns_plus_unexpected_plus_harness_errors=
                                            app + skips + jr + jt + unexp + herr, reconciles=(raw == app + skips + jr + jt + unexp + herr)))


def run_mix(run_, rig_schema, seed, run_idx, seconds, writer, workers=16):
    rng0 = random.Random(f"{seed}:mix:{run_idx}")
    out = dict(kind="mix", run_index=run_idx, seed=seed, seconds=seconds, workers=workers, status=PASS, failures=[],
               inconclusive=[], invalid_harness=[], counts={}, sqlstates={}, errors=[], v_checks=[])
    admin = db.connect(rig_schema, "mix-admin", 60000, role="fixture")
    stop = threading.Event()
    counts = collections.Counter(); sqls = collections.Counter(); errs = []; lock = threading.Lock()
    cur_op = {}; slow_ops = []; long_waits = []; waitwatch_errors = []; t0w = []   # diagnostico (no entra en el veredicto)
    try:
        # A-1: precondicion. El esquema debe estar VACIO antes de sembrar (stage_mix trunca antes de cada ejecucion) y las
        # invariantes limpias despues de sembrar. Si no, la ejecucion es INVALID_HARNESS: nunca se atribuye a las operaciones.
        pre_rows = {t: admin.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in
                    ("organizations", "profiles", "memberships", "classes", "assignments", "class_enrollments",
                     "class_join_codes", "invitations", "conversations", "help_turns")}
        out["precondition_rows_before_seed"] = pre_rows
        if any(pre_rows.values()):
            out["invalid_harness"].append(f"estado inicial contaminado antes de sembrar: {({k: v for k, v in pre_rows.items() if v})}")
        w = World(admin, rng0)
        v0 = verify.run_v(admin, org=None)
        out["precondition_v_after_seed"] = verify.v_summary(v0)
        if not verify.v_clean(v0):
            out["invalid_harness"].append(f"invariantes no limpias tras sembrar: {verify.v_summary(v0)}")
        if out["invalid_harness"]:
            raise _InvalidHarness()
        names, wts = zip(*WEIGHTS)

        def worker(i):
            rng = random.Random(f"{seed}:mix:{run_idx}:{i}")
            from . import ops as OPS
            conn = db.connect(rig_schema, f"mix-w{i}", config.LOCK_TIMEOUT_DET_MS, guard=(OPS.MECH == "advisory"), role="app")
            aux = db.connect(rig_schema, f"mix-aux{i}", config.LOCK_TIMEOUT_DET_MS, guard=False, role="fixture")
            try:
                while not stop.is_set():
                    kind = rng.choices(names, wts)[0]
                    t_op = time.monotonic(); cur_op[f"mix-w{i}"] = cur_op[f"mix-aux{i}"] = (kind, time.time())
                    try:
                        name, o = _one_op(w, conn, rng, kind, None, fx=aux)
                    except psycopg.Error as e:       # error fuera de Op (fixtures/lecturas auxiliares)
                        with lock:
                            sqls[e.sqlstate] += 1; errs.append(f"aux {kind}: {e.sqlstate} {str(e)[:120]}")
                        try: conn.execute("ROLLBACK")
                        except Exception: pass
                        continue
                    res = o["result"]
                    d_op = time.monotonic() - t_op
                    with lock:
                        if d_op > SLOW_OP_S and len(slow_ops) < 200:
                            slow_ops.append(dict(worker=i, kind=kind, op=name, result=res, sqlstate=o.get("sqlstate"),
                                                 seconds=round(d_op, 3), t=round(t_op - t0w[0], 1) if t0w else None))
                        counts[(name, res)] += 1
                        if o.get("sqlstate"):
                            sqls[o["sqlstate"]] += 1
                            if len(errs) < 50: errs.append(f"{name}: {o['sqlstate']} {o.get('error')}")
                        if res not in ("SKIP",) and name in ALLOWED and not o.get("sqlstate"):
                            if not _allowed(name, res):
                                errs.append(f"resultado inesperado {name}: {res}")
                                counts[("UNEXPECTED", f"{name}:{res}")] += 1
            except Exception as e:
                with lock: errs.append("HARNESS " + traceback.format_exc()[-600:]); counts[("HARNESS_ERROR", type(e).__name__)] += 1
            finally:
                conn.close(); aux.close()

        def jworker():
            conn = db.connect(rig_schema, "mix-j-expire", config.LOCK_TIMEOUT_DET_MS, role="app")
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

        def waitwatch():
            # Diagnostico (no entra en el veredicto): cada segundo, esperas de bloqueo de mas de LONG_WAIT_S con la cadena de
            # quienes bloquean (pg_blocking_pids), su estado, su transaccion, sus bloqueos y la operacion que el hilo del
            # arnes estaba ejecutando. Una entrada por (pid, query_start) esperando; se actualiza con el maximo observado.
            obs = db.connect(rig_schema, "mix-waitwatch", 5000, role="observer")
            seen = {}
            try:
                while not stop.wait(1.0):
                    try:
                        rows = obs.execute(_WAITS_SQL, (LONG_WAIT_S,)).fetchall()
                        for pid, app, qs, wait_s, wet, we, q, blockers in rows:
                            key = (pid, str(qs))
                            hold = []
                            for b in (blockers or []):
                                r = obs.execute(_HOLDER_SQL, (b,)).fetchone()
                                if r:
                                    bapp = r[1]
                                    hold.append(dict(pid=r[0], app=bapp, state=r[2], xact_s=r[3], since_state_s=r[4],
                                                     wait=f"{r[5]}:{r[6]}" if r[5] else None, query=r[7], blockers=r[8],
                                                     locks=r[9], harness_op=cur_op.get(bapp.split(':')[0]) if bapp else None))
                            ent = dict(t=round(time.monotonic() - t0w[0], 1) if t0w else None, pid=pid, app=app,
                                       wait_s=wait_s, wait=f"{wet}:{we}", query=q,
                                       harness_op=cur_op.get(app.split(':')[0]) if app else None, holders=hold)
                            with lock:
                                if key not in seen:
                                    if len(long_waits) < 300:
                                        seen[key] = len(long_waits); long_waits.append(ent)
                                elif wait_s >= long_waits[seen[key]]["wait_s"]:
                                    long_waits[seen[key]] = ent
                    except psycopg.Error as e:
                        with lock: waitwatch_errors.append(f"{e.sqlstate} {str(e)[:160]}")
                        try: obs.execute("ROLLBACK")
                        except Exception: pass
            except Exception:
                with lock: waitwatch_errors.append("HARNESS " + traceback.format_exc()[-400:])
            finally:
                obs.close()

        threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(workers)]
        threads.append(threading.Thread(target=jworker, daemon=True))
        threads.append(threading.Thread(target=waitwatch, daemon=True))
        t0 = time.monotonic(); t0w.append(t0)
        for t in threads: t.start()
        monitor = db.connect(rig_schema, "mix-monitor", 60000, role="observer")
        next_check = t0 + 10
        while time.monotonic() - t0 < seconds:
            time.sleep(0.25)
            if time.monotonic() >= next_check:
                next_check += 10
                v = verify.run_v(monitor, org=None)
                with lock: u = _units(counts)
                rec = dict(kind="mix_tick", run_index=run_idx, t=time.monotonic() - t0, v=verify.v_summary(v), v3_split=verify.v3_split(monitor),
                           app_ops=u["app_ops"], j_expire_runs=u["j_expire_runs"], j_expired_turns=u["j_expired_turns"], sqlstates=dict(sqls))
                writer.write(rec); out["v_checks"].append(rec["v"])
                if not verify.v_clean(v): out["failures"].append(f"invariant:V durante la mezcla {rec['v']}")
        stop.set()
        for t in threads: t.join(timeout=120)
        # conexiones colgadas?
        if any(t.is_alive() for t in threads):
            out["inconclusive"].append("hilos de la mezcla no terminaron (posible bloqueo prolongado)")
        # A-2 (v0.3.6): comprobacion final de J-expire con un criterio temporal coherente.
        #  - Instantanea al parar: turnos reserved con expires_at <= clock_timestamp() (id, expires_at, estado).
        #  - Pasada final: cada lote devuelve su instante de referencia t_ref (now() de SU transaccion).
        #  - Criterio: tras la pasada final NO puede quedar ningun turno reserved con expires_at <= t_ref del ULTIMO lote
        #    (ese lote vio todos los vencidos hasta t_ref y no salto ninguno: los trabajadores ya terminaron). Los que
        #    vencen entre t_ref y la comprobacion (t_chk) se registran como "vencidos despues de la referencia": no son fallo.
        snap = monitor.execute("SELECT id, expires_at, status, clock_timestamp() FROM help_turns WHERE status='reserved' "
                               "AND expires_at <= clock_timestamp() ORDER BY id").fetchall()
        out["j_backlog_at_stop"] = len(snap)
        t_snap = snap[0][3] if snap else monitor.execute("SELECT clock_timestamp()").fetchone()[0]
        jfinal = db.connect(rig_schema, "mix-j-final", 60000, role="app")   # la pasada final ESCRIBE: es una operacion
        try:
            batches = j_expire_all_ref(jfinal)
        finally:
            jfinal.close()
        out["j_final_run"] = sum(len(ids) for _, ids in batches)
        t_ref = batches[-1][0]
        rows = monitor.execute(
            "SELECT h.id, h.expires_at, h.status, clock_timestamp() FROM help_turns h WHERE h.status='reserved' "
            "AND h.expires_at <= clock_timestamp() ORDER BY h.id").fetchall()
        t_chk = rows[0][3] if rows else monitor.execute("SELECT clock_timestamp()").fetchone()[0]
        real = [r for r in rows if r[1] <= t_ref]
        late = [r for r in rows if r[1] > t_ref]
        after = {str(i): st for i, st in monitor.execute("SELECT id, status FROM help_turns WHERE id = ANY(%s::uuid[])",
                                                        ([r[0] for r in snap],)).fetchall()} if snap else {}
        out["j_final_check"] = dict(
            criterion="ningun turno reserved con expires_at <= t_ref del ultimo lote de la pasada final",
            t_snapshot=t_snap.isoformat(), t_ref_last_batch=t_ref.isoformat(), t_check=t_chk.isoformat(),
            batches=[dict(t_ref=t.isoformat(), n=len(ids)) for t, ids in batches],
            pending_violating=[dict(id=str(i), expires_at=e.isoformat(), status=st) for i, e, st, _ in real],
            expired_after_reference=[dict(id=str(i), expires_at=e.isoformat(), status=st) for i, e, st, _ in late],
            snapshot_turns=[dict(id=str(i), expires_at=e.isoformat(), status_before=st, status_after=after.get(str(i)))
                            for i, e, st, _ in snap])
        out["j_backlog_after_final_run"] = len(real)
        out["j_expired_after_reference"] = len(late)
        if real:
            out["failures"].append(f"j_expire:quedan {len(real)} turnos con expires_at <= t_ref de la pasada final sin expirar")
        not_closed = [t for t in out["j_final_check"]["snapshot_turns"] if t["status_after"] == "reserved"]
        if not_closed:
            out["failures"].append(f"j_expire:{len(not_closed)} turnos vencidos al parar siguen reserved tras la pasada final")
        v = verify.run_v(monitor, org=None)
        out["v_final"] = verify.v_summary(v)
        out["v3_split_final"] = verify.v3_split(monitor)
        if not verify.v_clean(v): out["failures"].append(f"invariant:V final {out['v_final']}")
        monitor.close()
        out["elapsed_s"] = time.monotonic() - t0
    except _InvalidHarness:
        pass
    except Exception as e:
        out["inconclusive"].append(f"{type(e).__name__}: {e}"); out["traceback"] = traceback.format_exc()[-1500:]
    finally:
        stop.set()
        try: admin.close()
        except Exception: pass
    out["counts"] = {f"{k[0]}|{k[1]}": v for k, v in sorted(counts.items(), key=lambda kv: str(kv[0]))}
    out["sqlstates"] = dict(sqls); out["errors"] = errs[:50]
    out["diag"] = dict(long_wait_threshold_s=LONG_WAIT_S, long_waits=long_waits, slow_op_threshold_s=SLOW_OP_S,
                       slow_ops=slow_ops, waitwatch_errors=waitwatch_errors[:20])
    # H13 (v0.3.7): unidades separadas. Antes `total_ops` sumaba TODAS las entradas del contador: operaciones de aplicacion,
    # SKIP (operacion no ejecutada por falta de candidato), ejecuciones del job J-expire y TURNOS expirados (filas), y ademas los
    # avisos UNEXPECTED (que duplican una operacion ya contada). Ahora cada magnitud va por separado y se reconcilia.
    out.update(_units(counts))
    if not out["counter_reconciliation"]["reconciles"]:
        out["invalid_harness"].append(f"contador de la mezcla no reconcilia: {out['counter_reconciliation']}")
    if sqls.get("40P01"): out["failures"].append(f"deadlock:{sqls['40P01']} x 40P01")
    if sqls.get("55P03"): out["failures"].append(f"lock_timeout:{sqls['55P03']} x 55P03")
    for k, v in counts.items():
        if k[0] == "UNEXPECTED": out["failures"].append(f"result_mismatch:{k[1]} x{v}")
        if k[0] == "HARNESS_ERROR": out["inconclusive"].append(f"{k[1]} x{v}")
    other = {k: v for k, v in sqls.items() if k not in ("40P01", "55P03")}
    if other: out["failures"].append(f"unexpected_sqlstate:{other}")
    out["status"] = (INVALID_HARNESS if out["invalid_harness"] else
                     INCONCLUSIVE if out["inconclusive"] else (FAIL if out["failures"] else PASS))
    writer.write(out)
    return out


class _InvalidHarness(Exception):
    pass
