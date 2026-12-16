"""Verificaciones POSTERIORES a la bateria formal (pedido 2026-12-16 08:52). No forman parte de la bateria del commit dfd6c3e:
se ejecutan despues, en un esquema propio, con el codigo del arnes SIN modificar (se importa; la instrumentacion es externa:
envoltorios de conexion y de Op.start/Op.finish definidos aqui). Escribe results/v035/posterior/<fecha>/.

D1  auditoria pg_locks de TODAS las rutas: mezcla secuencial (1 sesion) de N operaciones con los pickers de pocg/mix.py;
    antes de cada COMMIT se comparan los bloqueos de aviso concedidos con la matriz resuelta sobre el estado previo
    (recurso a recurso; bloqueos que faltan Y bloqueos que sobran). Rutas de salida temprana declaradas en EARLY_EXIT.
D2  equivalencia medicion/funcional: mismas sentencias (salvo set_config de application_name), mismos bloqueos y mismo orden
    para E8a y C3 en modo inanicion (label_steps=False, guardia off, lock_timeout 60 s) y en modo funcional; replay de los
    scripts pgbench REALMENTE usados en la bateria con lectura de pg_locks; pgbench con la guardia activada; coste de la guardia.
D3  referencia temporal de P2 en E8a: reproduccion (turno que vence mientras E8a espera un bloqueo); variante corregida
    PROPUESTA (solo aqui, no en el arnes); mismo efecto en la caducidad de codigos de C6.
D4  colision entre tablas que comparten espacio de nombres (R6: invitations y class_join_codes)."""
import json, os, random, re, subprocess, sys, threading, time, traceback, uuid, datetime
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import psycopg
from pocg import config, db, harness, ops as OPS, coverage as COV, fixtures as F, verify, mix
from pocg.ops import Op, E8a, C3, C6, C8, F1, ReadPoll

OPS.set_mech("advisory")
EARLY_EXIT = {   # (op, resultado) -> rangos que la operacion alcanza antes de decidir SIN escribir (derivado del codigo)
    ("E8a", "NOT_FOUND"): ["R3"], ("E8a", "NOT_ELIGIBLE"): ["R3"], ("E8a", "ALREADY_ANONYMIZED"): ["R3"],
    ("F1", "NOT_FOUND"): ["R1", "R3", "R4", "R5", "R7"],
}


class Trace:
    """Proxy de conexion que registra cada sentencia (sin alterar nada)."""
    def __init__(self, conn, hook=None):
        self.conn, self.sql, self.hook = conn, [], hook
    def execute(self, q, p=None):
        self.sql.append(q if isinstance(q, str) else str(q))
        r = self.conn.execute(q, p) if p is not None else self.conn.execute(q)
        if self.hook: self.hook(self, q)
        return r
    def __getattr__(self, k):
        return getattr(self.conn, k)


def spec_key(op, fx):
    if op.name == "E8a":
        r = fx.execute("SELECT role FROM memberships WHERE id=%s", (op.p["member"],)).fetchone()
        return "E8a_teacher" if r and r[0] == "teacher" else "E8a_student"
    return {c.name: k for k, c in COV.OP_CLASS.items() if k not in ("E8a_student", "E8a_teacher")}[op.name]


# ------------------------------------------------------------------ D1
def _install_audit(fx, stats, disc):
    """Instala la instrumentacion externa de Op.start/Op.finish; devuelve la funcion que la retira."""
    orig_start, orig_finish = Op.start, Op.finish

    def start(self, c):
        key = spec_key(self, fx)
        self._x_key = key
        self._x_res = {res: COV.RESOLVE[res](fx, self.p) if res != "conversation_of" else None for _, _, res in COV.SPEC[key]}
        return orig_start(self, c)

    def finish(self, c):
        if not self.done:
            self._advance()
        if self.error is None:
            held = COV._held(fx, c.info.backend_pid)
            key = self._x_key
            res = self._x_res
            if "conversation_of" in res:
                res["conversation_of"] = COV._ids(c, "SELECT id FROM conversations WHERE assignment_id=%s AND student_membership_id=%s",
                                                  self.p["assignment"], self.p["student"])
            ranks = EARLY_EXIT.get((self.name, self.result), [r for r, _, _ in COV.SPEC[key]])
            req = {}
            for rank, mode, rname in COV.SPEC[key]:
                if rank not in ranks: continue
                for u in (res.get(rname) or []):
                    req[(int(rank[1:]), COV.akey_py(u))] = "ExclusiveLock" if mode == "X" else "ShareLock"
            miss = [f"{k}:{m}" for k, m in req.items() if not (held.get(k) == "ExclusiveLock" or (m == "ShareLock" and held.get(k) == "ShareLock"))]
            extra = [f"{k}:{m}" for k, m in held.items() if k not in req]
            sk = f"{key}|{self.result}"
            s = stats.setdefault(sk, dict(n=0, missing=0, extra=0))
            s["n"] += 1
            if miss: s["missing"] += 1; disc.append(dict(op=sk, missing=miss, params={k: str(v) for k, v in self.p.items()}))
            if extra: s["extra"] += 1; disc.append(dict(op=sk, extra=extra, params={k: str(v) for k, v in self.p.items()}))
        return orig_finish(self, c)

    Op.start, Op.finish = start, finish
    def restore():
        Op.start, Op.finish = orig_start, orig_finish
    return restore


def d1_all_paths(run_, n_ops, seed, out):
    fx = db.connect(run_.schema, "xaudit-fx")
    conn = db.connect(run_.schema, "xaudit-op", config.LOCK_TIMEOUT_DET_MS, guard=True)
    rng = random.Random(f"{seed}:xaudit")
    w = mix.World(fx, rng)
    stats, disc = {}, []
    restore = _install_audit(fx, stats, disc)
    names, wts = zip(*mix.WEIGHTS)
    errors = {}
    try:
        for i in range(n_ops):
            kind = rng.choices(names, wts)[0]
            try:
                name, o = mix._one_op(w, conn, rng, kind, None)
                if o.get("sqlstate"): errors[o["sqlstate"]] = errors.get(o["sqlstate"], 0) + 1
            except psycopg.Error as e:
                errors[e.sqlstate] = errors.get(e.sqlstate, 0) + 1
                try: conn.execute("ROLLBACK")
                except Exception: pass
    finally:
        restore()
        fx.close(); conn.close()
    rec = dict(test="D1 auditoria de todas las rutas (mezcla secuencial)", n_ops=n_ops, seed=seed, by_op_result=stats,
               discrepancies=disc[:200], n_discrepancies=len(disc), sqlstates=errors,
               status="PASS" if not disc and not errors else "FAIL")
    out.append(rec); return rec


def d1b_forced_paths(run_, out, reps=50):
    """Rutas de rechazo SIN escritura que la mezcla secuencial no alcanzo (D1): se fuerzan con fixtures y se auditan igual."""
    from pocg.ops import B7, TurnTerminator
    fx = db.connect(run_.schema, "xaudit-fx")
    conn = db.connect(run_.schema, "xaudit-op", config.LOCK_TIMEOUT_DET_MS, guard=True)
    stats, disc = {}, []; errors = {}; wrong = []
    def mk(route):
        with fx.transaction():
            x = F.base(fx)
            if route == "E8a|NOT_FOUND":
                return E8a(member=F.U(), label_steps=False)
            if route == "E8a|NOT_ELIGIBLE":
                a = F.U(); fx.execute("INSERT INTO memberships (id, organization_id, role, status) VALUES (%s,%s,'org_admin','active')", (a, x.org))
                return E8a(member=a, label_steps=False)
            if route == "C8|ENROLLMENT_INVALID":
                e = F.add_enrollment(fx, x, x.S1, x.K1, "active")
                return C8(student=x.S1, klass=x.K1, enrollment=e, label_steps=False)
            if route == "B7|INVITATION_INVALID":
                F.add_invitation(fx, x, x.K1, x.S1)      # S1 'active' (no 'suspended'): la activacion no procede
                return B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv, label_steps=False)
            if route == "TURN_END|NOT_RESERVED":
                cv = F.add_conversation(fx, x, x.S1); t = F.add_turn(fx, cv, "expired", "now() - interval '1 minute'")
                return TurnTerminator(conversation=cv, turn=t, label_steps=False)
    routes = ["E8a|NOT_FOUND", "E8a|NOT_ELIGIBLE", "C8|ENROLLMENT_INVALID", "B7|INVITATION_INVALID", "TURN_END|NOT_RESERVED"]
    restore = _install_audit(fx, stats, disc)
    try:
        for route in routes:
            for i in range(reps):
                op = mk(route)
                try:
                    r = op.run_all(conn)
                    if r.get("sqlstate"): errors[r["sqlstate"]] = errors.get(r["sqlstate"], 0) + 1
                    if r["result"] != route.split("|")[1]: wrong.append(f"{route}: {r['result']}")
                except psycopg.Error as e:
                    errors[e.sqlstate] = errors.get(e.sqlstate, 0) + 1
                    try: conn.execute("ROLLBACK")
                    except Exception: pass
    finally:
        restore(); fx.close(); conn.close()
    covered = {k for k in stats}
    out.append(dict(test="D1b rutas de rechazo forzadas (no alcanzadas por D1)", reps_per_route=reps, by_op_result=stats,
                    discrepancies=disc[:100], n_discrepancies=len(disc), sqlstates=errors, wrong_result=wrong[:20],
                    status="PASS" if not disc and not errors and not wrong and len(covered) == len(routes) else "FAIL"))


# ------------------------------------------------------------------ D2
def d2_equivalence(run_, out):
    rig = db.Rig(run_.schema)
    recs = []
    try:
        for opname in ("E8a_student", "C3"):
            seqs, locks = {}, {}
            for mode in ("funcional", "medicion"):
                with rig.fx.transaction():
                    p = COV._fixture(rig.fx, opname)
                sess = db.Session(run_.schema, "M" if mode == "medicion" else "Fn", 60000 if mode == "medicion" else config.LOCK_TIMEOUT_DET_MS,
                                  guard=(mode == "funcional"))
                try:
                    tr = Trace(sess.conn)
                    op = COV.OP_CLASS[opname](label_steps=(mode == "funcional"), **p)
                    h = sess.ex.submit(op.run_hold, tr).result(60)
                    held = COV._held(rig.fx, sess.pid)
                    sess.ex.submit(op.run_rest, tr).result(60)
                    guard = sess.conn.execute("SELECT current_setting('pocg.guard', true), current_setting('lock_timeout')").fetchone()
                    # normaliza: quita set_config de application_name y sustituye ids por su papel
                    sub = {str(v): k for k, v in p.items()}
                    norm = []
                    for q in tr.sql:
                        if "set_config('application_name'" in q: continue
                        norm.append(q)
                    seqs[mode] = norm
                    # bloqueos en terminos de (ns, rol del recurso)
                    keys = COV._akeys(rig.fx, [u for res in [COV.RESOLVE[r](rig.fx, p) for _, _, r in COV.SPEC[opname]] for u in res])
                    locks[mode] = dict(n=len(held), modes=sorted(f"{ns}:{m}" for (ns, k), m in held.items()),
                                       session=dict(pocg_guard=guard[0], lock_timeout=guard[1]), result=op.result)
                finally:
                    sess.close()
            same_sql = seqs["funcional"] == seqs["medicion"]
            same_locks = locks["funcional"]["modes"] == locks["medicion"]["modes"]
            recs.append(dict(test=f"D2 equivalencia {opname}", same_statements_in_order=same_sql, same_lock_set=same_locks,
                             statements=seqs["funcional"], locks=locks,
                             differences="solo set_config(application_name) (instrumentacion), pocg.guard (comprobacion de prueba) y lock_timeout (60 s exigido por C.8)",
                             status="PASS" if same_sql and same_locks else "FAIL"))
    finally:
        rig.close()
    out.extend(recs)


def d2_pgbench_replay(run_, out, scripts_dir):
    """Ejecuta sentencia a sentencia los scripts de carga REALMENTE usados (F1) y lee pg_locks antes del COMMIT."""
    recs = []
    fx = db.connect(run_.schema, "xaudit-fx")
    for fn in sorted(os.listdir(scripts_dir)):
        if not fn.endswith("_f1.sql") or "W8" not in fn: continue
        text = open(os.path.join(scripts_dir, fn)).read()
        with fx.transaction():
            x = F.base(fx); E = F.add_enrollment(fx, x, x.S1, x.K1, "active")
            fx.execute("CREATE TABLE IF NOT EXISTS cur_target (target_class uuid)"); fx.execute("CREATE TABLE IF NOT EXISTS starv_students (idx int, student uuid)")
            fx.execute("TRUNCATE cur_target, starv_students"); fx.execute("INSERT INTO cur_target VALUES (%s)", (x.K1,))
            fx.execute("INSERT INTO starv_students VALUES (1, %s)", (x.S1,))
        # los scripts estaticos llevan ids de la bateria: se sustituyen por los del fixture, manteniendo su papel
        ids = re.findall(r"'([0-9a-f-]{36})'", text)
        uniq = list(dict.fromkeys(ids))
        c = db.connect(run_.schema, "xaudit-replay", 60000, guard=True)
        try:
            role_ids = {}
            if "e8a" in fn:   # orden de aparicion: org, S, K, T, E (ver starvation._f1_script)
                for old, new in zip(uniq, [x.org, x.S1, x.K1, x.T1, E]): text = text.replace(old, str(new))
            else:
                text = text.replace(uniq[0], str(x.org)) if uniq else text
            vars_ = {}
            held = None
            for line in text.splitlines():
                line = line.strip()
                if not line: continue
                if line.startswith("\\set"):
                    vars_["idx"] = "1"; continue
                q = line
                for k, v in vars_.items(): q = q.replace(f":{k}", v)
                gset = q.endswith("\\gset")
                q = q.replace("\\gset", "").rstrip()
                if q.upper().startswith("COMMIT"):
                    held = COV._held(fx, c.info.backend_pid)
                r = c.execute(q)
                if gset:
                    row = r.fetchone(); cols = [d.name for d in r.description]
                    vars_.update({k: str(v) for k, v in zip(cols, row)})
            p = dict(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=E)
            res = {rname: COV.RESOLVE[rname](fx, p) for _, _, rname in COV.SPEC["F1"]}
            req = {(int(r[1:]), COV.akey_py(u)): ("ExclusiveLock" if m == "X" else "ShareLock") for r, m, rn in COV.SPEC["F1"] for u in res[rn]}
            miss = [str(k) for k, m in req.items() if held.get(k) != m and held.get(k) != "ExclusiveLock"]
            extra = [str(k) for k in held if k not in req]
            recs.append(dict(test=f"D2 replay pgbench {fn}", missing=miss, extra=extra, held=len(held), required=len(req),
                             status="PASS" if not miss and not extra else "FAIL"))
        except Exception as e:
            recs.append(dict(test=f"D2 replay pgbench {fn}", status="INCONCLUSIVE", error=f"{type(e).__name__}: {e}", tb=traceback.format_exc()[-600:]))
        finally:
            c.close()
    fx.close()
    out.extend(recs)


def d2_pgbench_guard(run_, out, scripts_dir):
    """Los mismos scripts de carga con la guardia ACTIVADA: ninguna escritura sin su bloqueo (pgbench sin transacciones fallidas)."""
    fx = db.connect(run_.schema, "xaudit-fx")
    with fx.transaction():
        x = F.base(fx); E = F.add_enrollment(fx, x, x.S1, x.K1, "active")
    fx.close()
    src = [f for f in sorted(os.listdir(scripts_dir)) if f.startswith("e8a_W8") and f.endswith("_f1.sql")][0]
    text = open(os.path.join(scripts_dir, src)).read()
    uniq = list(dict.fromkeys(re.findall(r"'([0-9a-f-]{36})'", text)))
    for old, new in zip(uniq, [x.org, x.S1, x.K1, x.T1, E]): text = text.replace(old, str(new))
    path = os.path.join(run_.out_dir, "guard_" + src); open(path, "w").write(text)
    env = dict(os.environ, PGOPTIONS=f"-c search_path={run_.schema} -c pocg.guard=on -c lock_timeout=60000", PGAPPNAME="xaudit_pgbench")
    cmd = [os.path.join(config.PGBIN, "pgbench"), "-n", "-h", "127.0.0.1", "-p", "54329", "-U", "pocg_test", "-c", "8", "-j", "2", "-t", "200", "-f", path, "pocg"]
    p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=600)
    failed = re.search(r"number of failed transactions: (\d+)", p.stdout)
    done = re.search(r"number of transactions actually processed: (\d+)", p.stdout)
    ok = p.returncode == 0 and failed and failed.group(1) == "0" and "PX001" not in p.stderr and "POCG_GUARD" not in p.stderr
    out.append(dict(test="D2 pgbench F1 con guardia activada", command=" ".join(cmd), returncode=p.returncode,
                    processed=done and done.group(1), failed=failed and failed.group(1), stderr_tail=p.stderr[-800:],
                    status="PASS" if ok else "FAIL"))


def d2_guard_cost(run_, out, reps=300):
    """Coste de la guardia (por que se desactiva en la medicion de inanicion): E8a y C3 sin contencion, con y sin guardia."""
    rig = db.Rig(run_.schema); res = {}
    try:
        for g in (False, True):
            s = db.Session(run_.schema, "G", 60000, guard=g)
            try:
                for opname in ("E8a_student", "C3"):
                    d = []
                    for _ in range(reps):
                        with rig.fx.transaction():
                            p = COV._fixture(rig.fx, opname)
                        op = COV.OP_CLASS[opname](label_steps=False, **p)
                        t = time.monotonic(); s.ex.submit(op.run_all, s.conn).result(60); d.append(time.monotonic() - t)
                    d.sort(); res[f"{opname}|guardia={'on' if g else 'off'}"] = dict(p50=d[len(d) // 2], p99=d[int(len(d) * .99)], max=d[-1])
            finally:
                s.close()
    finally:
        rig.close()
    out.append(dict(test="D2 coste de la guardia", reps=reps, latency_s=res, status="INFO"))


# ------------------------------------------------------------------ D3
def _turn_expiry_test(run_, op_factory, label, expires_in=1.5, wait_for_expiry=True):
    """E8a espera un bloqueo R3 mientras el turno de S1 VENCE; se registra el instante que usa P2 (now()) y el reloj real."""
    rig = db.Rig(run_.schema)
    rec = dict(test=label)
    try:
        with rig.fx.transaction():
            x = F.base(rig.fx); cv = F.add_conversation(rig.fx, x, x.S1)
            t = F.add_turn(rig.fx, cv, "reserved", f"clock_timestamp() + interval '{expires_in} seconds'")
        exp = rig.fx.execute("SELECT expires_at FROM help_turns WHERE id=%s", (t,)).fetchone()[0]
        holder = ReadPoll(student=x.S1, klass=x.K1)            # F7 retiene R3 C (compartido) sobre S1: E8a (R3 X) espera
        rig.s2.submit(holder.run_hold).result(30)
        probe = {}
        def hook(tr, q):
            if "h.expires_at >" in q and "reserved" in q:
                probe["now_tx"], probe["clock"] = tr.conn.execute("SELECT now(), clock_timestamp()").fetchone()
        tr = Trace(rig.s1.conn, hook)
        op = op_factory(x)
        f = rig.s1.ex.submit(op.run_all, tr)
        obs = rig.obs.wait_blocked(rig.s1.pid, rig.s2.pid, f, None, config.T_MAX_HARNESS)
        # espera DELIBERADA de reloj: el objeto de la prueba es que el turno venza mientras E8a esta bloqueada
        if wait_for_expiry:
            while rig.fx.execute("SELECT clock_timestamp() > %s + interval '300 milliseconds'", (exp,)).fetchone()[0] is False:
                time.sleep(0.05)
        else:   # control: misma espera de bloqueo (~1.8 s) con un turno que sigue vigente
            time.sleep(1.8)
        rig.s2.submit(holder.run_rest).result(30)
        r = f.result(60)
        v = verify.run_v(rig.fx, org=x.org)
        anon = rig.fx.execute("SELECT anonymized_at FROM memberships WHERE id=%s", (x.S1,)).fetchone()[0]
        rec.update(observed_wait=obs["status"], expires_at=str(exp), p2_now_used=str(probe.get("now_tx")), clock_at_p2=str(probe.get("clock")),
                   turn_expired_at_check=(probe.get("clock") is not None and probe["clock"] > exp),
                   turn_live_for_p2=(probe.get("now_tx") is not None and exp > probe["now_tx"]),
                   result=r["result"], sqlstate=r["sqlstate"], anonymized_at=str(anon), V3=len(v["V3"]), V_clean=verify.v_clean(v))
    except Exception as e:
        rec.update(status="INCONCLUSIVE", error=f"{type(e).__name__}: {e}", tb=traceback.format_exc()[-800:])
    finally:
        rig.close()
    return rec


class E8aCheckInstant(E8a):
    """PARCHE PROPUESTO (solo en esta herramienta, NO aplicado al arnes): P2 y anonymized_at usan un unico instante
    t_check = clock_timestamp() tomado DESPUES de todos los bloqueos (tras la espera), en vez de now() (inicio de la transaccion)."""
    def body(self, c):
        class C:
            def __init__(s, c): s.c, s.t = c, None
            def execute(s, q, p=None):
                if "h.expires_at > now()" in q:
                    s.t = s.c.execute("SELECT clock_timestamp()").fetchone()[0]
                    q = q.replace("h.expires_at > now()", "h.expires_at > %s"); p = tuple(p) + (s.t,)
                if "anonymized_at=now()" in q:
                    if s.t is None: s.t = s.c.execute("SELECT clock_timestamp()").fetchone()[0]
                    q = q.replace("anonymized_at=now()", "anonymized_at=%s"); p = (s.t,) + tuple(p)
                return s.c.execute(q, p) if p is not None else s.c.execute(q)
            def __getattr__(s, k): return getattr(s.c, k)
        return (yield from E8a.body(self, C(c)))


def _cls(rec, ok, bad_label):
    if rec.get("status") == "INCONCLUSIVE": return rec
    if rec.get("sqlstate") or rec.get("observed_wait") != "blocked":
        rec["status"] = "INCONCLUSIVE"; rec.setdefault("error", f"prueba invalida: sqlstate={rec.get('sqlstate')} espera={rec.get('observed_wait')}")
    else:
        rec["status"] = bad_label if not ok(rec) else "PASS"
    return rec


def d3_temporal(run_, out):
    a = _turn_expiry_test(run_, lambda x: E8a(member=x.S1), "D3-a E8a ACTUAL: turno que vence durante la espera")
    a["expectation"] = "defecto si result=DEFERRED(in_flight_turn) con turn_expired_at_check=True"
    out.append(_cls(a, lambda r: not (r["result"] == "DEFERRED(in_flight_turn)" and r["turn_expired_at_check"]), "DEFECTO CONFIRMADO (T-1)"))
    b = _turn_expiry_test(run_, lambda x: E8aCheckInstant(member=x.S1), "D3-b PARCHE PROPUESTO: mismo caso")
    b["expectation"] = "ANONYMIZED y V3=0"
    out.append(_cls(b, lambda r: r["result"] == "ANONYMIZED" and r["V3"] == 0 and r["V_clean"], "FAIL"))
    c = _turn_expiry_test(run_, lambda x: E8aCheckInstant(member=x.S1), "D3-c PARCHE PROPUESTO: turno vigente (control)",
                          expires_in=600, wait_for_expiry=False)
    c["expectation"] = "DEFERRED(in_flight_turn) y V limpio"
    out.append(_cls(c, lambda r: r["result"] == "DEFERRED(in_flight_turn)" and r["V_clean"], "FAIL"))
    # C6: codigo que caduca mientras C6 espera R3 X
    rig = db.Rig(run_.schema); rec = dict(test="D3-d C6 ACTUAL: codigo que caduca durante la espera")
    try:
        with rig.fx.transaction():
            x = F.base(rig.fx); code = F.U()
            rig.fx.execute("INSERT INTO class_join_codes (id, class_id, status, expires_at) VALUES (%s,%s,'active', clock_timestamp() + interval '1.5 seconds')", (code, x.K1))
        exp = rig.fx.execute("SELECT expires_at FROM class_join_codes WHERE id=%s", (code,)).fetchone()[0]
        holder = ReadPoll(student=x.S1, klass=x.K1)
        rig.s2.submit(holder.run_hold).result(30)
        op = C6(student=x.S1, klass=x.K1, code=code)
        f = rig.s1.submit(op.run_all)
        obs = rig.obs.wait_blocked(rig.s1.pid, rig.s2.pid, f, None, config.T_MAX_HARNESS)
        while rig.fx.execute("SELECT clock_timestamp() > %s + interval '300 milliseconds'", (exp,)).fetchone()[0] is False:
            time.sleep(0.05)
        rig.s2.submit(holder.run_rest).result(30)
        r = f.result(60)
        rec.update(observed_wait=obs["status"], result=r["result"], sqlstate=r["sqlstate"], code_expires_at=str(exp),
                   expectation="defecto si result=OK: se acepta un codigo caducado en el momento efectivo de la comprobacion")
        _cls(rec, lambda q: q["result"] != "OK", "DEFECTO CONFIRMADO (T-2)")
    except Exception as e:
        rec.update(status="INCONCLUSIVE", error=f"{type(e).__name__}: {e}")
    finally:
        rig.close()
    out.append(rec)


# ------------------------------------------------------------------ D4
def d4_r6_cross_table(run_, out, seed):
    pool = COV.CollisionPool(seed + 7, 3)
    a, b = pool.take()
    rig = db.Rig(run_.schema); rec = dict(test="D4 colision entre tablas del espacio R6 (invitacion frente a codigo)", ids=[str(a), str(b)],
                                          key=COV.akey_py(a))
    try:
        with rig.fx.transaction():
            x = F.base(rig.fx)
            rig.fx.execute("INSERT INTO invitations (id, class_id, membership_id, status) VALUES (%s,%s,%s,'pending')", (a, x.K3, x.S1))
            rig.fx.execute("INSERT INTO class_join_codes (id, class_id, status, expires_at) VALUES (%s,%s,'active', now()+interval '1 day')", (b, x.K1))
        e8 = E8a(member=x.S1); c6 = C6(student=x.S2, klass=x.K1, code=b)
        h = rig.s1.submit(e8.run_hold).result(30)                       # E8a(S1) retiene R6 X sobre la invitacion a
        f = rig.s2.submit(c6.run_all)                                   # C6(S2) no comparte recurso: pide R6 X sobre el codigo b
        obs = rig.obs.wait_blocked(rig.s2.pid, rig.s1.pid, f, "R6", config.T_MAX_HARNESS)
        r1 = rig.s1.submit(e8.run_rest).result(30); r2 = f.result(30)
        v = verify.run_v(rig.fx, org=x.org)
        rec.update(c6_blocked_by_e8a_at=obs.get("step"), observed=obs["status"], results=[r1["result"], r2["result"]], V_clean=verify.v_clean(v),
                   status="PASS" if obs["status"] == "blocked" and r1["result"] == "ANONYMIZED" and r2["result"] == "OK" and verify.v_clean(v) else "FAIL",
                   meaning="contencion FALSA entre dos tablas del mismo espacio de nombres; resultados e invariantes correctos")
    except Exception as e:
        rec.update(status="INCONCLUSIVE", error=f"{type(e).__name__}: {e}", tb=traceback.format_exc()[-600:])
    finally:
        rig.close()
    out.append(rec)


# ------------------------------------------------------------------ D5
def d5_backlog_check_race(run_, out, rounds=200, step_ms=1, label="D5 recuento de pendientes tras la pasada final (hipotesis del fallo de la mezcla)"):
    """Hipotesis del fallo 'quedan N turnos vencidos tras la pasada final' de la mezcla: la comprobacion cuenta con un now()
    POSTERIOR al de la pasada de J-expire, y los turnos siguen venciendo entre ambos instantes. Se reproduce con turnos que
    vencen de forma continua y se compara el recuento con now() (comprobacion de la bateria) y con el instante de J (corregido)."""
    from pocg.ops import J_EXPIRE_SQL
    fx = db.connect(run_.schema, "xaudit-fx"); jc = db.connect(run_.schema, "xaudit-j")
    with fx.transaction():
        x = F.base(fx); cv = F.add_conversation(fx, x, x.S1)
        with fx.cursor() as cur:   # 1 turno vence cada 1 ms durante ~4 s
            cur.execute("INSERT INTO help_turns (id, conversation_id, status, expires_at) "
                        "SELECT gen_random_uuid(), %s, 'reserved', clock_timestamp() + interval '200 milliseconds' + (g * %s || ' milliseconds')::interval "
                        "FROM generate_series(1, %s) g", (cv, step_ms, int((rounds * 0.06 + 1) * 1000 / step_ms) + 50))
    hits_now = hits_tj = 0; worst = 0
    for i in range(rounds):
        jc.execute("BEGIN"); tj = jc.execute("SELECT now()").fetchone()[0]
        jc.execute(J_EXPIRE_SQL, (100000,)).fetchall(); jc.execute("COMMIT")
        n_now = fx.execute("SELECT count(*) FROM help_turns WHERE conversation_id=%s AND status='reserved' AND expires_at <= now()", (cv,)).fetchone()[0]
        n_tj = fx.execute("SELECT count(*) FROM help_turns WHERE conversation_id=%s AND status='reserved' AND expires_at <= %s", (cv, tj)).fetchone()[0]
        hits_now += n_now > 0; hits_tj += n_tj > 0; worst = max(worst, n_now)
        time.sleep(0.01)
    fx.close(); jc.close()
    out.append(dict(test=label, rounds=rounds, expiry_every_ms=step_ms,
                    rounds_with_pending_counted_with_now=hits_now, rounds_with_pending_counted_with_J_instant=hits_tj, max_pending_with_now=worst,
                    status="HIPOTESIS CONFIRMADA" if hits_now > 0 and hits_tj == 0 else ("HIPOTESIS NO CONFIRMADA" if hits_tj == 0 else "J DEJO PENDIENTES REALES")))


def main():
    import argparse
    ap = argparse.ArgumentParser(); ap.add_argument("--n-ops", type=int, default=30000); ap.add_argument("--seed", type=int, default=1001)
    ap.add_argument("--only", nargs="*"); ap.add_argument("--scripts", default="results/v035/advisory_pass1/starvation_scripts")
    a = ap.parse_args()
    outdir = os.path.join(ROOT, "results", "v035", "posterior", datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
    run_ = harness.Run(outdir, a.seed, config.FULL)
    env = harness.environment({"seed": a.seed}, "posterior"); env["lock_mech"] = "advisory"
    env["note"] = "verificaciones posteriores a la bateria formal; NO forman parte de ella"
    json.dump(env, open(os.path.join(outdir, "environment.json"), "w"), indent=1, ensure_ascii=False)
    run_.setup_schema()
    out = []
    steps = [("D1", lambda: d1_all_paths(run_, a.n_ops, a.seed, out)), ("D1b", lambda: d1b_forced_paths(run_, out)), ("D2a", lambda: d2_equivalence(run_, out)),
             ("D2b", lambda: d2_pgbench_replay(run_, out, os.path.join(ROOT, a.scripts))),
             ("D2c", lambda: d2_pgbench_guard(run_, out, os.path.join(ROOT, a.scripts))), ("D2d", lambda: d2_guard_cost(run_, out)),
             ("D3", lambda: d3_temporal(run_, out)), ("D4", lambda: d4_r6_cross_table(run_, out, a.seed)), ("D5", lambda: d5_backlog_check_race(run_, out)),
             ("D5b", lambda: d5_backlog_check_race(run_, out, rounds=200, step_ms=40, label="D5b mismo caso a ritmo de la mezcla (1 turno vence cada 40 ms)"))]
    try:
        for name, fn in steps:
            if a.only and name not in a.only: continue
            t = time.monotonic(); print(f"-- {name}", flush=True)
            try: fn()
            except Exception as e: out.append(dict(test=name, status="INCONCLUSIVE", error=f"{type(e).__name__}: {e}", tb=traceback.format_exc()[-1200:]))
            print(f"   {name} {time.monotonic() - t:.1f}s", flush=True)
            json.dump(out, open(os.path.join(outdir, "posterior.json"), "w"), indent=1, ensure_ascii=False, default=str)
    finally:
        run_.teardown()
    for r in out:
        print(r.get("test"), "->", r.get("status"), {k: r[k] for k in r if k in ("result", "turn_expired_at_check", "turn_live_for_p2", "n_discrepancies", "same_statements_in_order", "same_lock_set", "missing", "extra", "failed", "latency_s", "c6_blocked_by_e8a_at", "rounds_with_pending_counted_with_now", "rounds_with_pending_counted_with_J_instant", "error")})
    print("salida:", outdir)


if __name__ == "__main__":
    main()
