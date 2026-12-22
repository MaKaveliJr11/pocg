"""Verificaciones POSTERIORES a la bateria formal (v0.3.6). No forman parte de la bateria: se ejecutan despues, en un esquema
propio, con el codigo del arnes SIN modificar (se importa; la instrumentacion es externa: envoltorios de Op.start/Op.finish
definidos aqui y un disparador de registro de escrituras instalado desde el catalogo). Escribe <results>/posterior/<fecha>/.

D1  auditoria pg_locks de las rutas de la mezcla: N operaciones secuenciales con los selectores de pocg/mix.py; antes de cada
    COMMIT se comparan los bloqueos de aviso concedidos con la matriz resuelta sobre el estado previo (faltan Y sobran).
D1b TODAS las rutas: los resultados posibles de cada operacion se ENUMERAN del codigo (AST de pocg/ops.py, no de SPEC); cada
    uno se fuerza con su receta y se audita igual. Una ruta enumerada sin receta, o una receta que no produce su resultado,
    es un FALLO.
D2  equivalencia medicion/funcional (E8a, C3): mismas sentencias y bloqueos; replay de los scripts pgbench REALES de la
    bateria leyendo pg_locks; pgbench con la guardia activa; coste de la guardia.
D5  comprobacion final de J-expire: criterio antiguo (now() posterior) frente al de A-2 (t_ref del lote), vencimientos continuos.
D6  auditoria de ESCRITURAS independiente de SPEC: disparador AFTER en todas las tablas del catalogo; se ejecutan D1 + D1b + una
    pasada de J-expire; cada escritura se atribuye por xid a la operacion que la hizo. Columnas P1/P2 extraidas del TEXTO de
    V1-V7 y de las lecturas P1/P2 de E8a. Se comprueba: (a) ninguna escritura de columnas P1/P2 fuera de una operacion
    inventariada (salvo J-expire con su unica transicion); (b) escrituras observadas = declaradas (coverage.WRITES)."""
import ast, inspect, json, os, random, re, subprocess, sys, time, traceback, datetime
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import psycopg
from pocg import config, db, harness, install, ops as OPS, coverage as COV, fixtures as F, verify, mix, pgconn
from pocg.ops import Op, E8a, C1, C3, C4, C6, C7, C8, B3, B7, F1, M1, TurnTerminator, ArchiveClass, Unenroll, ReadPoll, RevokeInvitation, RevokeCode, OrgUpdate, AddSeats, CancelSeats, CancelPending, B5

OPS.set_mech("advisory")
EARLY_EXIT = {   # (op, resultado) -> rangos que la operacion alcanza antes de decidir SIN escribir (derivado del codigo)
    ("E8a", "NOT_FOUND"): ["R3"], ("E8a", "NOT_ELIGIBLE"): ["R3"], ("E8a", "ALREADY_ANONYMIZED"): ["R3"],
    # v0.3.8 4d (X4): los rechazos de F1 ya no salen antes: toman la ruta completa (R8 X de la conversacion si existe) y llegan a HOLD
}


class Trace:
    """Proxy de conexion que registra cada sentencia (sin alterar nada)."""
    def __init__(self, conn):
        self.conn, self.sql = conn, []
    def execute(self, q, p=None):
        self.sql.append(q if isinstance(q, str) else str(q))
        return self.conn.execute(q, p) if p is not None else self.conn.execute(q)
    def __getattr__(self, k):
        return getattr(self.conn, k)


def spec_key(op, fx):
    """Entrada de la matriz que corresponde a ESTA ejecucion. v0.3.7: si la inscripcion (clase, estudiante) ya existe al empezar,
    C6/C7/B3/B7/M1 con klass siguen la ruta de reactivacion (`*_re`, con R7 X de esa fila)."""
    if op.name == "E8a":
        r = fx.execute("SELECT role FROM memberships WHERE id=%s", (op.p["member"],)).fetchone()
        return "E8a_teacher" if r and r[0] == "teacher" else "E8a_student"
    if op.name == "M1":
        if op.p.get("klass") is None:
            return "M1"
        return "M1_class_re" if COV.RESOLVE["m1_pair_enrollments"](fx, op.p) else "M1_class"
    base = {c.name: k for k, c in COV.OP_CLASS.items()
            if k not in ("E8a_student", "E8a_teacher", "M1", "M1_class") and not k.endswith("_re")}[op.name]
    pair = "c6_pair" if op.name == "C6" else "pair_enrollment"           # v0.3.8 4b: C6(profile, code) sin student/klass
    if base + "_re" in COV.SPEC and COV.RESOLVE[pair](fx, op.p):
        return base + "_re"
    return base


def _install_audit(fx, stats, disc, executed=None):
    """Instrumentacion externa de Op.start/Op.finish: compara pg_locks antes del COMMIT con la matriz. Devuelve 'restore'."""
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
            held = COV._held(fx, pgconn.backend_pid(c))
            key, res = self._x_key, self._x_res
            if "conversation_of" in res:
                res["conversation_of"] = COV._ids(c, "SELECT id FROM conversations WHERE assignment_id=%s AND student_membership_id=%s",
                                                  self.p["assignment"], self.p["student"])
            ranks = EARLY_EXIT.get((self.name, self.result), [r for r, _, _ in COV.SPEC[key]])
            req = {}
            for rank, mode, rname in COV.SPEC[key]:
                if rank not in ranks: continue
                for u in (res.get(rname) or []):
                    k = COV.key_of(fx, rname, u)
                    req[k] = "ExclusiveLock" if mode == "X" or req.get(k) == "ExclusiveLock" else "ShareLock"
            miss = [f"R{COV.decode(k)[0]}.{COV.decode(k)[1]}:{k}:{m}" for k, m in req.items()
                    if not (held.get(k) == "ExclusiveLock" or (m == "ShareLock" and held.get(k) == "ShareLock"))]
            extra = [f"{k}:{m}" for k, m in held.items() if k not in req]
            sk = f"{key}|{self.result}"
            s = stats.setdefault(sk, dict(n=0, missing=0, extra=0))
            s["n"] += 1
            if miss: s["missing"] += 1; disc.append(dict(op=sk, missing=miss, params={k: str(v) for k, v in self.p.items()}))
            if extra: s["extra"] += 1; disc.append(dict(op=sk, extra=extra, params={k: str(v) for k, v in self.p.items()}))
        r = orig_finish(self, c)
        if executed is not None:
            executed.append(dict(xid=self.xid, key=self._x_key, result=self.result, sqlstate=self.sqlstate))
        return r

    Op.start, Op.finish = start, finish

    def restore():
        Op.start, Op.finish = orig_start, orig_finish
    return restore


# ------------------------------------------------------------------ D1
def d1_all_paths(run_, n_ops, seed, out, executed=None):
    fx = db.connect(run_.schema, "xaudit-fx", role="fixture")
    conn = db.connect(run_.schema, "xaudit-op", config.LOCK_TIMEOUT_DET_MS, guard=True, role="app")
    rng = random.Random(f"{seed}:xaudit")
    w = mix.World(fx, rng)
    stats, disc = {}, []
    restore = _install_audit(fx, stats, disc, executed)
    names, wts = zip(*mix.WEIGHTS)
    errors = {}
    try:
        for i in range(n_ops):
            kind = rng.choices(names, wts)[0]
            try:
                name, o = mix._one_op(w, conn, rng, kind, None, fx=fx)
                if o.get("sqlstate"): errors[o["sqlstate"]] = errors.get(o["sqlstate"], 0) + 1
            except psycopg.Error as e:
                errors[e.sqlstate] = errors.get(e.sqlstate, 0) + 1
                try: conn.execute("ROLLBACK")
                except Exception: pass
    finally:
        restore()
        fx.close(); conn.close()
    rec = dict(test="D1 auditoria de las rutas de la mezcla (secuencial)", n_ops=n_ops, seed=seed, by_op_result=stats,
               discrepancies=disc[:200], n_discrepancies=len(disc), sqlstates=errors,
               status="PASS" if not disc and not errors else "FAIL")
    out.append(rec); return rec


# ------------------------------------------------------------------ D1b
def enumerate_routes():
    """Resultados posibles de cada operacion leidos del CODIGO (AST de pocg/ops.py), sin ejecutar nada.
    v0.3.7: ademas de los literales devueltos por `return` y asignados a variables, resuelve
      - las tablas de transicion de inscripcion del modulo (T_*: el 2.o elemento de cada valor es un resultado) que se pasan a
        `ensure_enrollment`, cuyo resultado de alta es 'CREATED';
      - `"OK" if res == "CREATED" else res`  -> {"OK"} U (valores de res - {"CREATED"});
      - f"{res}/{eres}" (M1 con klass)       -> producto de los valores de ambas variables;
      - v0.3.8 4c: capr = self.cap_check(...) -> {"ENTITLEMENT_LIMIT", "INTERNAL"}.
    Las combinaciones del producto que el codigo no puede producir se declaran en INFEASIBLE con su justificacion."""
    tree = ast.parse(open(os.path.join(ROOT, "pocg", "ops.py"), encoding="utf-8").read())
    tables = {}
    def _tab_strs(d, acc):
        for v in d.values:
            if isinstance(v, ast.Dict): _tab_strs(v, acc)
            elif isinstance(v, ast.Tuple) and len(v.elts) == 2 and isinstance(v.elts[1], ast.Constant): acc.add(v.elts[1].value)
        return acc
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict) and getattr(node.targets[0], "id", "").startswith("T_"):
            tables[node.targets[0].id] = _tab_strs(node.value, set())
    def ens_vals(call):
        a = call.args[4] if len(call.args) > 4 else None
        name = a.id if isinstance(a, ast.Name) else (a.value.id if isinstance(a, ast.Subscript) else None)
        return {"CREATED"} | tables.get(name, set())
    # v0.3.8 4d: funciones auxiliares que devuelven resultados (F1._evaluate, _class_owner_check): literales de sus return
    fn_lits = {}
    for fdef in ast.walk(tree):
        if isinstance(fdef, ast.FunctionDef) and fdef.name != "body":
            def _rl(e):
                if isinstance(e, ast.Constant) and isinstance(e.value, str): return {e.value}
                if isinstance(e, ast.IfExp): return _rl(e.body) | _rl(e.orelse)
                return set()
            fn_lits[fdef.name] = set().union(*[_rl(r.value) for r in ast.walk(fdef) if isinstance(r, ast.Return) and r.value is not None])
    out = {}
    for node in tree.body:
        if not (isinstance(node, ast.ClassDef) and any(getattr(b, "id", None) == "Op" for b in node.bases)): continue
        name = next((st.value.value for st in node.body if isinstance(st, ast.Assign) and getattr(st.targets[0], "id", None) == "name"), node.name)
        lits = set()
        for fn in (n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == "body"):
            vals = {}
            for sub in ast.walk(fn):
                if isinstance(sub, ast.Assign):
                    t = sub.targets[0]
                    if isinstance(t, ast.Name) and isinstance(sub.value, ast.Constant) and isinstance(sub.value.value, str):
                        vals.setdefault(t.id, set()).add(sub.value.value)
                    if (isinstance(t, ast.Tuple) and isinstance(t.elts[0], ast.Name) and isinstance(sub.value, ast.Call)
                            and getattr(sub.value.func, "attr", None) == "ensure_enrollment"):
                        vals.setdefault(t.elts[0].id, set()).update(ens_vals(sub.value))
                    # v0.3.8 4c: capr = self.cap_check(...) -> 'ENTITLEMENT_LIMIT' o 'INTERNAL' (literales de Op.cap_check)
                    if (isinstance(t, ast.Name) and isinstance(sub.value, ast.Call)
                            and getattr(sub.value.func, "attr", None) == "cap_check"):
                        vals.setdefault(t.id, set()).update({"ENTITLEMENT_LIMIT", "INTERNAL"})
                    elif (isinstance(t, ast.Name) and isinstance(sub.value, ast.Call)
                          and (getattr(sub.value.func, "id", None) or getattr(sub.value.func, "attr", None)) in fn_lits):
                        vals.setdefault(t.id, set()).update(fn_lits[getattr(sub.value.func, "id", None) or sub.value.func.attr])
            def ev(e):
                if isinstance(e, ast.Constant) and isinstance(e.value, str): return {e.value}
                if isinstance(e, ast.Name): return set(vals.get(e.id, set()))
                if isinstance(e, ast.IfExp):
                    body, orelse = ev(e.body), ev(e.orelse)
                    t = e.test
                    if (isinstance(t, ast.Compare) and isinstance(t.left, ast.Name) and isinstance(t.ops[0], ast.Eq)
                            and isinstance(t.comparators[0], ast.Constant) and isinstance(e.orelse, ast.Name) and e.orelse.id == t.left.id):
                        orelse -= {t.comparators[0].value}
                    return body | orelse
                if isinstance(e, ast.JoinedStr):
                    acc = {""}
                    for part in e.values:
                        opts = ({part.value} if isinstance(part, ast.Constant) else ev(part.value) if isinstance(part, ast.FormattedValue) else set())
                        acc = {a + o for a in acc for o in opts}
                    return acc
                return set()
            for sub in ast.walk(fn):
                if isinstance(sub, ast.Return) and sub.value is not None: lits |= ev(sub.value)
            lits |= vals.get("res", set()) if name not in ("C6", "C7", "B3", "B7") and not any(
                isinstance(s_, ast.Return) and isinstance(s_.value, ast.JoinedStr) for s_ in ast.walk(fn)) else set()
        out[name] = lits - INFEASIBLE.get(name, {}).keys()
    return out


# Rutas del producto que el codigo NO puede producir (justificacion revisable). Membresia recien creada: id nuevo, sin inscripciones.
INFEASIBLE = {"M1": {f"CREATED/{e}": "una membresia CREATED tiene un id nuevo, sin ninguna inscripcion previa"
                     for e in ("REACTIVATED", "PROMOTED", "ALREADY_ENROLLED", "ALREADY_PENDING")},
            # v0.3.8 4b: el literal CREATED viene de ensure_enrollment; C6 lo traduce (`return "OK" if res == "CREATED" else res`)
            "C6": {"CREATED": "C6 responde OK cuando ensure_enrollment devuelve CREATED; CREATED nunca sale de C6"},
            # v0.3.8 4d: OK_NOOP es un marcador interno de la mutacion MUT-H26-ARCHIVE; C3 y ARCHIVE lo traducen a OK
            "C3": {"OK_NOOP": "marcador interno de MUT-H26-ARCHIVE (solo con _mut_h26_archive); se traduce a OK"},
            "ARCHIVE": {"OK_NOOP": "marcador interno de MUT-H26-ARCHIVE (solo con _mut_h26_archive); se traduce a OK"}}


def _recipes():
    """(operacion, resultado) -> funcion(fx) -> instancia de Op. Datos creados por fx (sin guardia)."""
    R = {}
    def reg(op, res):
        def d(f): R[(op, res)] = f; return f
        return d
    nl = dict(label_steps=False)
    def _pf(c):
        pf = F.U(); c.execute("INSERT INTO profiles VALUES (%s,'active')", (pf,)); return pf
    @reg("E8a", "NOT_FOUND")
    def _(c): F.base(c); return E8a(member=F.U(), **nl)
    @reg("E8a", "NOT_ELIGIBLE")
    def _(c):
        x = F.base(c); a = F.U(); c.execute("INSERT INTO memberships (id, organization_id, role, status) VALUES (%s,%s,'org_admin','active')", (a, x.org))
        return E8a(member=a, **nl)
    @reg("E8a", "ALREADY_ANONYMIZED")
    def _(c): x = F.base(c); c.execute("UPDATE memberships SET anonymized_at=now(), status='removed' WHERE id=%s", (x.S1,)); return E8a(member=x.S1, **nl)
    @reg("E8a", "DEFERRED(active_enrollment)")
    def _(c): x = F.base(c); F.add_enrollment(c, x, x.S1, x.K1, "active"); return E8a(member=x.S1, **nl)
    @reg("E8a", "DEFERRED(pending_enrollment)")
    def _(c): x = F.base(c); F.add_enrollment(c, x, x.S1, x.K1, "pending"); return E8a(member=x.S1, **nl)
    @reg("E8a", "DEFERRED(in_flight_turn)")
    def _(c): x = F.base(c); F.add_turn(c, F.add_conversation(c, x, x.S1), "reserved"); return E8a(member=x.S1, **nl)
    @reg("E8a", "DEFERRED(not_authorized)")
    def _(c): x = F.base(c); return E8a(member=x.S1, authorization=None, **nl)
    @reg("E8a", "DEFERRED(active_class)")
    def _(c): x = F.base(c); return E8a(member=x.P1, **nl)
    @reg("E8a", "ANONYMIZED")
    def _(c): x = F.base(c); F.add_enrollment(c, x, x.S1, x.K2, "active"); F.add_invitation(c, x, x.K1, x.S1); return E8a(member=x.S1, **nl)
    @reg("C1", "OK")
    def _(c): x = F.base(c); return C1(org=x.org, teacher=x.P1, **nl)
    @reg("C1", "TEACHER_INVALID")
    def _(c): x = F.base(c); return C1(org=x.org, teacher=x.S1, **nl)
    @reg("C3", "OK")
    def _(c): x = F.base(c); return C3(teacher=x.PM, klass=x.K2, **nl)
    @reg("C3", "TEACHER_INVALID")
    def _(c): x = F.base(c); c.execute("UPDATE memberships SET status='removed' WHERE id=%s", (x.PM,)); return C3(teacher=x.PM, klass=x.K2, **nl)
    @reg("C3", "INVALID_STATE_TRANSITION")
    def _(c): x = F.base(c); return C3(teacher=x.P1, klass=x.K1, **nl)                    # 4d H26: K1 ya activa
    @reg("C3", "FORBIDDEN")
    def _(c): x = F.base(c); return C3(teacher=x.P1, klass=x.K2, **nl)                    # K2 es de PM
    @reg("C3", "NOT_FOUND")
    def _(c): x = F.base(c); return C3(teacher=x.P1, klass=F.U(), **nl)
    @reg("ARCHIVE", "FORBIDDEN")
    def _(c): x = F.base(c); return ArchiveClass(teacher=x.PM, klass=x.K1, **nl)
    @reg("ARCHIVE", "INVALID_STATE_TRANSITION")
    def _(c): x = F.base(c); return ArchiveClass(teacher=x.PM, klass=x.K2, **nl)          # K2 ya archivada
    @reg("ARCHIVE", "NOT_FOUND")
    def _(c): x = F.base(c); return ArchiveClass(teacher=x.P1, klass=F.U(), **nl)
    @reg("ARCHIVE", "TEACHER_INVALID")
    def _(c): x = F.base(c); return ArchiveClass(teacher=x.S1, klass=x.K1, **nl)
    @reg("C4", "ALREADY_ASSIGNED")
    def _(c): x = F.base(c); return C4(new_teacher=x.P1, klass=x.K1, **nl)
    @reg("C4", "NOT_FOUND")
    def _(c): x = F.base(c); return C4(new_teacher=x.PM, klass=F.U(), **nl)
    @reg("C4", "OK")
    def _(c): x = F.base(c); return C4(new_teacher=x.PM, klass=x.K1, **nl)
    @reg("C4", "TEACHER_INVALID")
    def _(c): x = F.base(c); return C4(new_teacher=x.S1, klass=x.K1, **nl)
    @reg("C6", "OK")
    def _(c):   # v0.3.8 4b: fila A1 (alta de membresia pending + inscripcion pending); las filas I1/U7 siguen en las demas recetas
        x = F.base(c); F.set_mode(c, x.org, "code_with_approval"); F.add_code(c, x)
        p = F.U(); c.execute("INSERT INTO profiles VALUES (%s,'active')", (p,))
        return C6(profile=p, code=x.code, **nl)
    @reg("C6", "CODE_INVALID")
    def _(c):
        x = F.base(c); F.add_code(c, x); c.execute("UPDATE class_join_codes SET status='revoked' WHERE id=%s", (x.code,))
        return C6(student=x.S1, klass=x.K1, code=x.code, **nl)
    @reg("C6", "ALREADY_ENROLLED")
    def _(c): x = F.base(c); F.add_code(c, x); F.add_enrollment(c, x, x.S1, x.K1, "active"); return C6(student=x.S1, klass=x.K1, code=x.code, **nl)
    @reg("C7", "OK")
    def _(c): x = F.base(c); return C7(student=x.S1, klass=x.K1, **nl)
    @reg("C7", "NOT_FOUND")
    def _(c): x = F.base(c); return C7(student=F.U(), klass=x.K1, **nl)
    @reg("C7", "CLASS_ARCHIVED")
    def _(c): x = F.base(c); return C7(student=x.S1, klass=x.K2, **nl)                    # 4d H24
    @reg("C7", "ALREADY_ENROLLED")
    def _(c): x = F.base(c); F.add_enrollment(c, x, x.S1, x.K1, "active"); return C7(student=x.S1, klass=x.K1, **nl)
    @reg("C8", "OK")
    def _(c): x = F.base(c); return C8(student=x.S1, klass=x.K1, enrollment=F.add_enrollment(c, x, x.S1, x.K1, "pending"), **nl)
    @reg("C8", "NOT_FOUND")
    def _(c): x = F.base(c); return C8(student=x.P1, klass=x.K1, enrollment=F.add_enrollment(c, x, x.S1, x.K1, "pending"), **nl)
    @reg("C8", "INVALID_STATE_TRANSITION")
    def _(c): x = F.base(c); return C8(student=x.S1, klass=x.K1, enrollment=F.add_enrollment(c, x, x.S1, x.K1, "active"), **nl)
    @reg("B3", "OK")
    def _(c): x = F.base(c); F.add_invitation(c, x); return B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv, **nl)
    # v0.3.8 etapa 4a: organizacion suspendida (DA-3), REVOKE_INV (DA-2) y ORG_UPDATE
    @reg("B3", "ORG_UNAVAILABLE")
    def _(c):
        x = F.base(c); F.add_invitation(c, x); c.execute("UPDATE organizations SET status='suspended' WHERE id=%s", (x.org,))
        return B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv, **nl)
    @reg("B7", "ORG_UNAVAILABLE")
    def _(c):
        x = F.base(c); F.add_invitation(c, x); F.make_pending_activation(c, x)
        c.execute("UPDATE organizations SET status='suspended' WHERE id=%s", (x.org,))
        return B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv, **nl)
    @reg("REVOKE_INV", "OK")
    def _(c): x = F.base(c); F.add_invitation(c, x); return RevokeInvitation(invitation=x.inv, **nl)
    @reg("REVOKE_INV", "INVALID_STATE_TRANSITION")
    def _(c): x = F.base(c); F.add_invitation(c, x, status="accepted"); return RevokeInvitation(invitation=x.inv, **nl)
    @reg("REVOKE_INV", "NOT_FOUND")
    def _(c): F.base(c); return RevokeInvitation(invitation=F.U(), **nl)
    # v0.3.8 etapa 4b: C6 por modo (§7), REVOKE_CODE (DA-5)
    @reg("C6", "INTERNAL")
    def _(c):   # A12: S1 pending con inscripcion active (V14) en code_with_approval; 4c: el pending se inyecta
        x = F.base(c); F.set_mode(c, x.org, "code_with_approval"); F.add_code(c, x); F.add_enrollment(c, x, x.S1, x.K1, "active")
        o = C6(profile=x.prof_S1, code=x.code, **nl)
        o._inject = [("UPDATE memberships SET status='pending' WHERE id=%s", (x.S1,), "memberships", 1)]
        return o
    @reg("REVOKE_CODE", "OK")
    def _(c): x = F.base(c); F.add_code(c, x); return RevokeCode(code=x.code, **nl)
    @reg("REVOKE_CODE", "INVALID_STATE_TRANSITION")
    def _(c): x = F.base(c); F.add_code(c, x, status="revoked"); return RevokeCode(code=x.code, **nl)
    @reg("REVOKE_CODE", "NOT_FOUND")
    def _(c): F.base(c); return RevokeCode(code=F.U(), **nl)
    # v0.3.8 etapa 4c: capacidad por clase, paquetes, CANCEL_PENDING, B5 (ENMIENDA E2-E4, E6)
    def _full(c, x, K=None):
        K = K or x.K1
        c.execute("UPDATE classes SET seat_base=(SELECT count(*) FROM class_enrollments WHERE class_id=%s AND status IN ('pending','active')) "
                  "WHERE id=%s", (K, K))
    @reg("C6", "ENTITLEMENT_LIMIT")
    def _(c): x = F.base(c); F.set_mode(c, x.org, "code_auto"); F.add_code(c, x); _full(c, x); return C6(profile=_pf(c), code=x.code, **nl)
    @reg("C7", "ENTITLEMENT_LIMIT")
    def _(c): x = F.base(c); _full(c, x); return C7(student=x.S1, klass=x.K1, **nl)
    @reg("B3", "ENTITLEMENT_LIMIT")
    def _(c): x = F.base(c); F.add_invitation(c, x); _full(c, x); return B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv, **nl)
    @reg("B7", "ENTITLEMENT_LIMIT")
    def _(c):
        x = F.base(c); F.add_invitation(c, x); F.make_pending_activation(c, x); _full(c, x)
        return B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv, **nl)
    @reg("M1", "ENTITLEMENT_LIMIT")
    def _(c): x = F.base(c); _full(c, x); return M1(org=x.org, profile=_pf(c), new_id=F.U(), klass=x.K1, **nl)
    def _null(c, x): c.execute("UPDATE classes SET seat_base=NULL WHERE id=%s", (x.K1,))
    @reg("C7", "INTERNAL")
    def _(c): x = F.base(c); _null(c, x); return C7(student=x.S1, klass=x.K1, **nl)          # entitlement_not_configured
    @reg("B3", "INTERNAL")
    def _(c): x = F.base(c); F.add_invitation(c, x); _null(c, x); return B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv, **nl)
    @reg("M1", "INTERNAL")
    def _(c): x = F.base(c); _null(c, x); return M1(org=x.org, profile=_pf(c), new_id=F.U(), klass=x.K1, **nl)
    @reg("ADD_SEATS", "OK")
    def _(c): x = F.base(c); return AddSeats(klass=x.K1, seats=5, **nl)
    @reg("ADD_SEATS", "CLASS_INVALID")
    def _(c): x = F.base(c); return AddSeats(klass=x.K2, seats=5, **nl)
    @reg("ADD_SEATS", "NOT_FOUND")
    def _(c): F.base(c); return AddSeats(klass=F.U(), seats=5, **nl)
    def _pack(c, x, st="active"):
        pk = F.U(); c.execute("INSERT INTO class_seat_packs (id, class_id, seats, status) VALUES (%s,%s,5,%s)", (pk, x.K1, st)); return pk
    @reg("CANCEL_SEATS", "OK")
    def _(c): x = F.base(c); return CancelSeats(pack=_pack(c, x), **nl)
    @reg("CANCEL_SEATS", "INVALID_STATE_TRANSITION")
    def _(c): x = F.base(c); return CancelSeats(pack=_pack(c, x, "cancelled"), **nl)
    @reg("CANCEL_SEATS", "NOT_FOUND")
    def _(c): F.base(c); return CancelSeats(pack=F.U(), **nl)
    @reg("CANCEL_PENDING", "OK")
    def _(c):   # membresia pending de perfil active sin otra solicitud: tambien la retira (ruta con UPDATE de memberships)
        x = F.base(c); c.execute("UPDATE memberships SET status='pending' WHERE id=%s", (x.S1,))
        return CancelPending(enrollment=_e(c, x, "pending"), **nl)
    @reg("CANCEL_PENDING", "INVALID_STATE_TRANSITION")
    def _(c): x = F.base(c); return CancelPending(enrollment=_e(c, x, "active"), **nl)
    @reg("CANCEL_PENDING", "NOT_FOUND")
    def _(c): F.base(c); return CancelPending(enrollment=F.U(), **nl)
    @reg("B5", "OK")
    def _(c): x = F.base(c); return B5(org=x.org, profile=F.U(), new_id=F.U(), **nl)
    @reg("B5", "VALIDATION_FAILED")
    def _(c): x = F.base(c); return B5(org=x.org, profile=x.prof_S1, new_id=F.U(), **nl)
    @reg("B5", "ORG_UNAVAILABLE")
    def _(c): x = F.base(c); c.execute("UPDATE organizations SET status='suspended' WHERE id=%s", (x.org,)); return B5(org=x.org, profile=F.U(), new_id=F.U(), **nl)
    @reg("ORG_UPDATE", "OK")
    def _(c): x = F.base(c); return OrgUpdate(org=x.org, status="suspended", **nl)
    @reg("ORG_UPDATE", "INVALID_STATE_TRANSITION")
    def _(c): x = F.base(c); return OrgUpdate(org=x.org, status="active", **nl)
    @reg("ORG_UPDATE", "NOT_FOUND")
    def _(c): F.base(c); return OrgUpdate(org=F.U(), status="suspended", **nl)
    @reg("B3", "INVITATION_INVALID")
    def _(c):
        x = F.base(c); F.add_invitation(c, x); c.execute("UPDATE invitations SET status='accepted' WHERE id=%s", (x.inv,))
        return B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv, **nl)
    @reg("B7", "OK")
    def _(c):
        x = F.base(c); F.add_invitation(c, x)
        F.make_pending_activation(c, x)
        return B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv, **nl)
    @reg("B7", "INVITATION_INVALID")
    def _(c): x = F.base(c); F.add_invitation(c, x); return B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv, **nl)
    @reg("F1", "OK")
    def _(c):
        x = F.base(c); F.add_conversation(c, x, x.S1)
        return F1(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=F.add_enrollment(c, x, x.S1, x.K1, "active"), **nl)
    @reg("F1", "NOT_FOUND")
    def _(c): x = F.base(c); return F1(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=F.add_enrollment(c, x, x.S1, x.K1, "pending"), **nl)
    @reg("TURN_END", "OK")
    def _(c): x = F.base(c); cv = F.add_conversation(c, x, x.S1); return TurnTerminator(conversation=cv, turn=F.add_turn(c, cv, "reserved"), **nl)
    @reg("TURN_END", "ALREADY_COMMITTED")
    def _(c):   # 4d X5
        x = F.base(c); cv = F.add_conversation(c, x, x.S1)
        return TurnTerminator(conversation=cv, turn=F.add_turn(c, cv, "committed"), **nl)
    def _f1(c, x, prep=None):
        e = F.add_enrollment(c, x, x.S1, x.K1, "active")
        if prep: prep(c, x)
        return F1(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=e, **nl)
    @reg("F1", "ACCOUNT_SUSPENDED")
    def _(c): x = F.base(c); return _f1(c, x, lambda c, x: c.execute("UPDATE memberships SET status='suspended' WHERE id=%s", (x.S1,)))
    @reg("F1", "ORG_UNAVAILABLE")
    def _(c): x = F.base(c); return _f1(c, x, lambda c, x: c.execute("UPDATE organizations SET status='suspended' WHERE id=%s", (x.org,)))
    @reg("F1", "ASSIGNMENT_UNAVAILABLE")
    def _(c): x = F.base(c); return _f1(c, x, lambda c, x: c.execute("UPDATE classes SET status='archived' WHERE id=%s", (x.K1,)))
    @reg("F1", "ENTITLEMENT_LIMIT")
    def _(c):
        x = F.base(c)
        return _f1(c, x, lambda c, x: (c.execute("UPDATE classes SET seat_base=0 WHERE id=%s", (x.K1,)),
                                       c.execute("INSERT INTO class_seat_packs (id, class_id, seats, status) VALUES (%s,%s,1,'cancelled')", (F.U(), x.K1))))
    @reg("ARCHIVE", "OK")
    def _(c): x = F.base(c); return ArchiveClass(teacher=x.P1, klass=x.K1, **nl)
    @reg("UNENROLL", "OK")
    def _(c): x = F.base(c); return Unenroll(student=x.S1, klass=x.K1, enrollment=F.add_enrollment(c, x, x.S1, x.K1, "active"), **nl)
    @reg("F7", "OK")
    def _(c): x = F.base(c); return ReadPoll(student=x.S1, klass=x.K1, **nl)
    @reg("M1", "CREATED")
    def _(c): x = F.base(c); return M1(org=x.org, profile=_pf(c), new_id=F.U(), **nl)
    @reg("M1", "ALREADY_MEMBER")
    def _(c): x = F.base(c); return M1(org=x.org, profile=x.prof_S1, new_id=F.U(), **nl)
    @reg("M1", "REACTIVATED")
    def _(c):
        x = F.base(c); c.execute("UPDATE memberships SET status='removed' WHERE id=%s", (x.S1,))
        return M1(org=x.org, profile=x.prof_S1, new_id=F.U(), **nl)
    @reg("M1", "ORG_UNAVAILABLE")
    def _(c):
        x = F.base(c); c.execute("UPDATE organizations SET status='suspended' WHERE id=%s", (x.org,))
        return M1(org=x.org, profile=_pf(c), new_id=F.U(), **nl)
    @reg("M1", "CLASS_INVALID")
    def _(c): x = F.base(c); return M1(org=x.org, profile=_pf(c), new_id=F.U(), klass=x.K2, **nl)
    # ---- v0.3.7: reinscripcion (D1-D4), relaciones (H15-H18), D5, D7, H12
    def _e(c, x, st, who=None, k=None):
        e = F.add_enrollment(c, x, who or x.S1, k or x.K1, st)
        if st == "removed": c.execute("UPDATE class_enrollments SET removed_at=now(), removal_reason='manual' WHERE id=%s", (e,))
        return e
    @reg("C6", "ALREADY_PENDING")
    def _(c): x = F.base(c); F.add_code(c, x); _e(c, x, "pending"); return C6(student=x.S1, klass=x.K1, code=x.code, **nl)
    @reg("C6", "REACTIVATED_PENDING")
    def _(c): x = F.base(c); F.add_code(c, x); _e(c, x, "removed"); return C6(student=x.S1, klass=x.K1, code=x.code, **nl)
    @reg("C7", "ALREADY_PENDING")
    def _(c): x = F.base(c); _e(c, x, "pending"); return C7(student=x.S1, klass=x.K1, **nl)
    @reg("C7", "REACTIVATED")
    def _(c): x = F.base(c); _e(c, x, "removed"); return C7(student=x.S1, klass=x.K1, **nl)
    for st, res in (("active", "ALREADY_ENROLLED"), ("pending", "PROMOTED"), ("removed", "REACTIVATED")):
        @reg("B3", res)
        def _(c, st=st): x = F.base(c); F.add_invitation(c, x); _e(c, x, st); return B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv, **nl)
        if st != "active":   # v0.3.8: con la inscripcion active, S pending viola V14 y B7 responde INTERNAL (receta aparte)
            @reg("B7", res)
            def _(c, st=st):
                x = F.base(c); F.add_invitation(c, x); _e(c, x, st)
                F.make_pending_activation(c, x)
                return B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv, **nl)
    @reg("B7", "INTERNAL")
    def _(c):   # B7-21 (integrity_v14); 4c: la inscripcion active de S pending se inyecta (T-V14 permanente)
        x = F.base(c); F.add_invitation(c, x); F.make_pending_activation(c, x)
        o = B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv, **nl)
        o._inject = [("INSERT INTO class_enrollments (id, class_id, student_membership_id, status) VALUES (%s,%s,%s,'active')",
                      (F.U(), x.K1, x.S1), "class_enrollments", 1)]
        return o
    @reg("UNENROLL", "NOT_FOUND")
    def _(c): x = F.base(c); return Unenroll(student=x.S1, klass=x.K1, enrollment=_e(c, x, "active", who=x.S2), **nl)
    @reg("UNENROLL", "INVALID_STATE_TRANSITION")
    def _(c): x = F.base(c); return Unenroll(student=x.S1, klass=x.K1, enrollment=_e(c, x, "removed"), **nl)
    @reg("TURN_END", "TURN_EXPIRED")
    def _(c):
        x = F.base(c); cv = F.add_conversation(c, x, x.S1)
        return TurnTerminator(conversation=cv, turn=F.add_turn(c, cv, "reserved", "now() - interval '1 minute'"), **nl)
    @reg("TURN_END", "NOT_FOUND")
    def _(c):
        x = F.base(c); cv = F.add_conversation(c, x, x.S1); cv2 = F.add_conversation(c, x, x.S2)
        return TurnTerminator(conversation=cv2, turn=F.add_turn(c, cv, "reserved"), **nl)
    @reg("M1", "VALIDATION_FAILED")
    def _(c): x = F.base(c); return M1(org=x.org, profile=_pf(c), new_id=F.U(), target_status="removed", **nl)
    @reg("M1", "PROFILE_INVALID")
    def _(c):
        x = F.base(c); pf = F.U(); c.execute("INSERT INTO profiles VALUES (%s,'provisioned')", (pf,))
        return M1(org=x.org, profile=pf, new_id=F.U(), **nl)
    @reg("M1", "INVALID_STATE_TRANSITION")
    def _(c):   # v0.3.8 DA-6: viva suspended + target pending
        x = F.base(c); c.execute("UPDATE memberships SET status='suspended' WHERE id=%s", (x.S1,))
        return M1(org=x.org, profile=x.prof_S1, new_id=F.U(), target_status="pending", **nl)
    @reg("M1", "CREATED/CREATED")
    def _(c): x = F.base(c); return M1(org=x.org, profile=_pf(c), new_id=F.U(), klass=x.K1, **nl)
    # membresia: ALREADY_MEMBER (S1 activa) o REACTIVATED (S1 retirada); inscripcion de S1 en K1 segun el estado previo
    for mst, mres in (("active", "ALREADY_MEMBER"), ("removed", "REACTIVATED")):
        for est, eres, es in ((None, "CREATED", "active"), ("removed", "REACTIVATED", "active"), ("pending", "PROMOTED", "active"),
                              ("active", "ALREADY_ENROLLED", "active"), ("pending", "ALREADY_PENDING", "pending")):
            @reg("M1", f"{mres}/{eres}")
            def _(c, mst=mst, est=est, es=es):
                x = F.base(c)
                # 4c (T-V14 permanente): una membresia removed no puede tener inscripciones vivas; para reactivar CON una
                # inscripcion viva previa se parte de 'suspended' (DA-6: puede conservarlas), que M1 tambien reactiva.
                st0 = "suspended" if (mst == "removed" and est in ("pending", "active")) else mst
                if st0 != "active": c.execute("UPDATE memberships SET status=%s WHERE id=%s", (st0, x.S1))
                if est: _e(c, x, est)
                return M1(org=x.org, profile=x.prof_S1, new_id=F.U(), klass=x.K1, enroll_status=es, **nl)
    return R


def d1b_all_routes(run_, out, reps=30, executed=None):
    routes = enumerate_routes()
    R = _recipes()
    enumerated = {(op, r) for op, rs in routes.items() for r in rs}
    no_recipe = sorted(enumerated - set(R))
    recipe_not_in_code = sorted(set(R) - enumerated)
    fx = db.connect(run_.schema, "xaudit-fx", role="fixture")
    conn = db.connect(run_.schema, "xaudit-op", config.LOCK_TIMEOUT_DET_MS, guard=True, role="app")
    stats, disc = {}, []; errors = {}; wrong = []
    restore = _install_audit(fx, stats, disc, executed)
    try:
        for (op, res), mk in sorted(R.items()):
            for i in range(reps):
                with fx.transaction():
                    o = mk(fx)
                if getattr(o, "_inject", None):          # 4c: corrupcion previa solo por inyeccion (T-V14 permanente, DR6-3b)
                    install.inject_corruption(run_.schema, o._inject)
                try:
                    r = o.run_all(conn)
                    if r.get("sqlstate"): errors[f"{op}|{res}:{r['sqlstate']}"] = errors.get(f"{op}|{res}:{r['sqlstate']}", 0) + 1
                    if r["result"] != res: wrong.append(f"{op}|{res}: obtuvo {r['result']} ({r.get('error')})")
                except psycopg.Error as e:
                    errors[f"{op}|{res}:{e.sqlstate}"] = errors.get(f"{op}|{res}:{e.sqlstate}", 0) + 1
                    try: conn.execute("ROLLBACK")
                    except Exception: pass
    finally:
        restore(); fx.close(); conn.close()
    out.append(dict(test="D1b TODAS las rutas enumeradas del codigo (AST), forzadas y auditadas", reps_per_route=reps,
                    enumerated={k: sorted(v) for k, v in routes.items()}, routes_enumerated=len(enumerated), routes_with_recipe=len(R),
                    routes_without_recipe=[f"{a}|{b}" for a, b in no_recipe], recipes_not_in_code=[f"{a}|{b}" for a, b in recipe_not_in_code],
                    by_op_result=stats, discrepancies=disc[:100], n_discrepancies=len(disc), sqlstates=errors, wrong_result=wrong[:20],
                    status="PASS" if not (disc or errors or wrong or no_recipe or recipe_not_in_code) else "FAIL"))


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
                    sess.ex.submit(op.run_hold, tr).result(60)
                    held = COV._held(rig.fx, sess.pid)
                    sess.ex.submit(op.run_rest, tr).result(60)
                    st = sess.conn.execute("SELECT current_setting('pocg.guard', true), current_setting('lock_timeout'), "
                                           "current_setting('pocg.fixed_clock', true)").fetchone()
                    seqs[mode] = [q for q in tr.sql if "set_config('application_name'" not in q]
                    locks[mode] = dict(n=len(held), modes=sorted(f"R{COV.decode(k)[0]}.{COV.decode(k)[1]}:{m}" for k, m in held.items()),
                                       session=dict(pocg_guard=st[0], lock_timeout=st[1], fixed_clock=st[2]), result=op.result)
                finally:
                    sess.close()
            same_sql = seqs["funcional"] == seqs["medicion"]
            same_locks = locks["funcional"]["modes"] == locks["medicion"]["modes"]
            no_fixed_clock = all(not (l["session"]["fixed_clock"] or "") for l in locks.values())
            recs.append(dict(test=f"D2 equivalencia {opname}", same_statements_in_order=same_sql, same_lock_set=same_locks,
                             fixed_clock_unset=no_fixed_clock, statements=seqs["funcional"], locks=locks,
                             differences="solo set_config(application_name) (instrumentacion), pocg.guard (comprobacion de prueba) y lock_timeout (60 s exigido por C.8)",
                             status="PASS" if same_sql and same_locks and no_fixed_clock else "FAIL"))
    finally:
        rig.close()
    out.extend(recs)


def d2_pgbench_replay(run_, out, scripts_dir):
    """Ejecuta sentencia a sentencia los scripts de carga REALMENTE usados (F1, W=8) y lee pg_locks antes del COMMIT."""
    recs = []
    fx = db.connect(run_.schema, "xaudit-fx", role="fixture")
    for fn in sorted(os.listdir(scripts_dir)):
        if not fn.endswith("_f1.sql") or "W8" not in fn: continue
        text = open(os.path.join(scripts_dir, fn)).read()
        with fx.transaction():
            x = F.base(fx); E = F.add_enrollment(fx, x, x.S1, x.K1, "active")
            with db.connect(run_.schema, "xaudit-ddl", role="owner") as own:
                own.execute("CREATE TABLE IF NOT EXISTS cur_target (target_class uuid)"); own.execute("CREATE TABLE IF NOT EXISTS starv_students (idx int, student uuid)")
            fx.execute("DELETE FROM cur_target"); fx.execute("DELETE FROM starv_students"); fx.execute("INSERT INTO cur_target VALUES (%s)", (x.K1,))
            fx.execute("INSERT INTO starv_students VALUES (1, %s)", (x.S1,))
        uniq = list(dict.fromkeys(re.findall(r"'([0-9a-f-]{36})'", text)))
        c = db.connect(run_.schema, "xaudit-replay", 60000, guard=True, role="app")
        try:
            if "e8a" in fn:
                for old, new in zip(uniq, [x.org, x.S1, x.K1, x.T1, E]): text = text.replace(old, str(new))
            else:
                text = text.replace(uniq[0], str(x.org)) if uniq else text
            vars_ = {}; held = None
            for line in text.splitlines():
                line = line.strip()
                if not line: continue
                if line.startswith("\\set"):
                    vars_["idx"] = "1"; continue
                q = line
                for k, v in vars_.items(): q = q.replace(f":{k}", v)
                gset = q.endswith("\\gset"); q = q.replace("\\gset", "").rstrip()
                if q.upper().startswith("COMMIT"):
                    held = COV._held(fx, pgconn.backend_pid(c))
                r = c.execute(q)
                if gset:
                    row = r.fetchone(); cols = [d.name for d in r.description]
                    vars_.update({k: str(v) for k, v in zip(cols, row)})
            p = dict(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=E)
            req = {}
            for r_, m, rn in COV.SPEC["F1"]:
                for u in COV.RESOLVE[rn](fx, p):
                    req[COV.key_of(fx, rn, u)] = "ExclusiveLock" if m == "X" else "ShareLock"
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
    fx = db.connect(run_.schema, "xaudit-fx", role="fixture")
    with fx.transaction():
        x = F.base(fx); E = F.add_enrollment(fx, x, x.S1, x.K1, "active")
    fx.close()
    src = [f for f in sorted(os.listdir(scripts_dir)) if f.startswith("e8a_W8") and f.endswith("_f1.sql")][0]
    text = open(os.path.join(scripts_dir, src)).read()
    uniq = list(dict.fromkeys(re.findall(r"'([0-9a-f-]{36})'", text)))
    for old, new in zip(uniq, [x.org, x.S1, x.K1, x.T1, E]): text = text.replace(old, str(new))
    path = os.path.join(run_.out_dir, "guard_" + src); open(path, "w").write(text)
    env = dict(os.environ, PGOPTIONS=f"-c search_path={run_.schema} -c pocg.guard=on -c lock_timeout=60000", PGAPPNAME="xaudit_pgbench")
    cmd = [os.path.join(config.PGBIN, "pgbench"), "-n", "-h", "127.0.0.1", "-p", "54329", "-U", "pocg_app", "-c", "8", "-j", "2", "-t", "200", "-f", path, "pocg"]
    p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=600)
    failed = re.search(r"number of failed transactions: (\d+)", p.stdout)
    done = re.search(r"number of transactions actually processed: (\d+)", p.stdout)
    ok = p.returncode == 0 and failed and failed.group(1) == "0" and "PX001" not in p.stderr and "POCG_GUARD" not in p.stderr
    out.append(dict(test="D2 pgbench F1 con guardia activada", command=" ".join(cmd), returncode=p.returncode,
                    processed=done and done.group(1), failed=failed and failed.group(1), stderr_tail=p.stderr[-800:],
                    status="PASS" if ok else "FAIL"))


def d2_guard_cost(run_, out, reps=300):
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


# ------------------------------------------------------------------ D5
def d5_backlog_check(run_, out, rounds=200, step_ms=1, label="D5"):
    """Criterio antiguo (contar con now() posterior a la pasada) frente al de A-2 (contar con t_ref del lote) con turnos que
    vencen de forma continua. El nuevo debe dar 0 pendientes; el antiguo muestra los falsos pendientes."""
    fx = db.connect(run_.schema, "xaudit-fx", role="fixture"); jc = db.connect(run_.schema, "xaudit-j", role="app")
    with fx.transaction():
        x = F.base(fx); cv = F.add_conversation(fx, x, x.S1)
        fx.execute("INSERT INTO help_turns (id, conversation_id, status, expires_at) "
                   "SELECT gen_random_uuid(), %s, 'reserved', clock_timestamp() + interval '200 milliseconds' + (g * %s || ' milliseconds')::interval "
                   "FROM generate_series(1, %s) g", (cv, step_ms, int((rounds * 0.06 + 1) * 1000 / step_ms) + 50))
    old = new = 0; worst = 0
    for i in range(rounds):
        t_ref, _ = OPS.j_expire_batch_ref(jc, 100000)
        n_now = fx.execute("SELECT count(*) FROM help_turns WHERE conversation_id=%s AND status='reserved' AND expires_at <= now()", (cv,)).fetchone()[0]
        n_ref = fx.execute("SELECT count(*) FROM help_turns WHERE conversation_id=%s AND status='reserved' AND expires_at <= %s", (cv, t_ref)).fetchone()[0]
        old += n_now > 0; new += n_ref > 0; worst = max(worst, n_now)
        time.sleep(0.01)
    fx.close(); jc.close()
    out.append(dict(test=f"{label} comprobacion final de J-expire: criterio antiguo frente a A-2 (vence 1 turno cada {step_ms} ms)",
                    rounds=rounds, expiry_every_ms=step_ms, rounds_with_false_pending_old_criterion=old,
                    rounds_with_pending_new_criterion=new, max_pending_old=worst, status="PASS" if new == 0 else "FAIL"))


# ------------------------------------------------------------------ D6
WLOG_SQL = r"""
CREATE UNLOGGED TABLE pocg_wlog (xid text, app text, tbl text, op text, cols text[], at timestamptz DEFAULT clock_timestamp());
CREATE FUNCTION pocg_wlog_fn() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE c text[];
BEGIN
  IF TG_OP = 'UPDATE' THEN
    SELECT array_agg(n.key ORDER BY n.key) INTO c FROM jsonb_each(to_jsonb(NEW)) n WHERE to_jsonb(OLD) -> n.key IS DISTINCT FROM n.value;
  ELSIF TG_OP = 'INSERT' THEN
    SELECT array_agg(n.key ORDER BY n.key) INTO c FROM jsonb_each(to_jsonb(NEW)) n WHERE n.value <> 'null'::jsonb;
  ELSE
    c := ARRAY['*'];
  END IF;
  INSERT INTO pocg_wlog (xid, app, tbl, op, cols) VALUES (pg_current_xact_id()::xid::text, current_setting('application_name'), TG_TABLE_NAME, TG_OP, c);
  RETURN NULL;
END $$;
DO $$ DECLARE t text; BEGIN
  FOR t IN SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = current_schema() AND c.relkind = 'r' AND c.relname NOT LIKE 'pocg\_%' LOOP
    EXECUTE format('CREATE TRIGGER pocg_wlog AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION pocg_wlog_fn()', t);
  END LOOP; END $$;
"""


def p1p2_columns():
    """Columnas que determinan P1/P2, extraidas del TEXTO de las consultas V1-V7 (verify._Q) y de las lecturas P1/P2 de E8a
    (codigo fuente de E8a.body): alias.columna resuelto con los alias de FROM/JOIN. Fuente independiente de SPEC."""
    texts = list(verify._Q.values()) + [inspect.getsource(E8a.body)]
    cols = {}
    for t in texts:
        al = {a: tb for tb, a in re.findall(r"(?:FROM|JOIN)\s+(\w+)\s+(\w+)\b", t) if a.upper() not in ("ON", "WHERE", "JOIN", "GROUP")}
        for a, col in re.findall(r"\b(\w+)\.(\w+)\b", t):
            if a in al: cols.setdefault(al[a], set()).add(col)
    return {k: sorted(v) for k, v in cols.items()}


def d6_write_audit(run_, out, n_ops, seed):
    with db.connect(run_.schema, "xaudit-wlog", role="owner") as c:
        c.execute(WLOG_SQL)
    executed, sub = [], []
    d1_all_paths(run_, n_ops, seed + 1, sub, executed)
    d1b_all_routes(run_, sub, 10, executed)
    with db.connect(run_.schema, "xaudit-fx", role="fixture") as fx:
        x = F.base(fx); cv = F.add_conversation(fx, x, x.S1)
        for _ in range(20): F.add_turn(fx, cv, "reserved", "now() - interval '1 minute'")
    jc = db.connect(run_.schema, "xaudit-j-expire", role="app"); OPS.j_expire_all(jc); jc.close()
    # control negativo: una escritura de columnas P1/P2 hecha FUERA de cualquier operacion debe aparecer como hallazgo
    with db.connect(run_.schema, "xaudit-control-rogue", role="app") as rc:
        rc.execute("UPDATE class_enrollments SET status='removed' WHERE id = (SELECT id FROM class_enrollments WHERE status='active' LIMIT 1)")
    rel = p1p2_columns()
    with db.connect(run_.schema, "xaudit-read", role="observer") as c:
        log = c.execute("SELECT xid, app, tbl, op, cols FROM pocg_wlog").fetchall()
    by_xid = {e["xid"]: e for e in executed if e["xid"]}
    observed, outside, findings = {}, {}, []
    for xid, app, tbl, op, cols in log:
        touches = op != "UPDATE" or bool(set(cols or []) & set(rel.get(tbl, [])))
        e = by_xid.get(xid)
        if e:
            observed.setdefault(e["key"], set()).add((tbl, op))
            continue
        k = f"{app}|{tbl}|{op}|{','.join(sorted(cols or []))[:80]}"
        outside[k] = outside.get(k, 0) + 1
        if tbl in rel and touches:
            if app == "xaudit-j-expire" and tbl == "help_turns" and op == "UPDATE" and set(cols or []) == {"status"}:
                continue                                   # J-expire: su unica transicion, justificada
            if app.startswith("xaudit-fx"):
                continue                                   # datos de prueba creados por el arnes (conexion de fixtures)
            findings.append(f"escritura de columnas P1/P2 fuera de una operacion inventariada: {k}")
    decl_vs_obs = {}
    for key, obs in observed.items():
        decl = COV.WRITES.get(key, set())
        decl_vs_obs[key] = dict(observed=sorted(map(list, obs)), declared=sorted(map(list, decl)),
                                undeclared=sorted(map(list, obs - decl)), declared_not_observed=sorted(map(list, decl - obs)))
        for t in obs - decl: findings.append(f"{key}: escritura no declarada en WRITES {t}")
    control = [f for f in findings if "xaudit-control-rogue" in f]
    findings = [f for f in findings if "xaudit-control-rogue" not in f]
    if not control: findings.append("control negativo NO detectado: la auditoria no ve escrituras fuera de las operaciones")
    unexercised = sorted(set(COV.WRITES) - set(observed) - {k for k, v in COV.WRITES.items() if not v})
    if unexercised: findings.append(f"operaciones con escrituras declaradas que no se observaron: {unexercised}")
    out.append(dict(test="D6 auditoria de escrituras independiente de SPEC (disparador de catalogo + xid)", p1p2_columns=rel,
                    log_rows=len(log), ops_attributed=len(by_xid), writes_by_op=decl_vs_obs, writes_outside_ops=outside,
                    findings=findings, negative_control_detected=control, sub_audits=[{k: v for k, v in r.items() if k in ("test", "status", "n_discrepancies")} for r in sub],
                    status="PASS" if not findings and all(r["status"] == "PASS" for r in sub) else "FAIL"))


def main():
    import argparse
    ap = argparse.ArgumentParser(); ap.add_argument("--n-ops", type=int, default=30000); ap.add_argument("--seed", type=int, default=1001)
    ap.add_argument("--scripts", required=True, help="starvation_scripts de la bateria formal")
    ap.add_argument("--results", default="results/v036"); ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    outdir = os.path.join(ROOT, a.results, "posterior", datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
    run_ = harness.Run(outdir, a.seed, config.FULL)
    env = harness.environment({"seed": a.seed}, "posterior"); env["lock_mech"] = "advisory"
    env["note"] = "verificaciones posteriores a la bateria formal; NO forman parte de ella"
    json.dump(env, open(os.path.join(outdir, "environment.json"), "w"), indent=1, ensure_ascii=False)
    run_.setup_schema()
    out = []
    steps = [("D1", lambda: d1_all_paths(run_, a.n_ops, a.seed, out)), ("D1b", lambda: d1b_all_routes(run_, out)),
             ("D2a", lambda: d2_equivalence(run_, out)),
             ("D2b", lambda: d2_pgbench_replay(run_, out, os.path.join(ROOT, a.scripts))),
             ("D2c", lambda: d2_pgbench_guard(run_, out, os.path.join(ROOT, a.scripts))), ("D2d", lambda: d2_guard_cost(run_, out)),
             ("D5", lambda: d5_backlog_check(run_, out)), ("D5b", lambda: d5_backlog_check(run_, out, step_ms=40, label="D5b")),
             ("D6", lambda: d6_write_audit(run_, out, max(2000, a.n_ops // 3), a.seed))]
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
        print(r.get("test"), "->", r.get("status"), {k: r[k] for k in r if k in ("n_discrepancies", "same_statements_in_order", "same_lock_set",
              "missing", "extra", "failed", "routes_without_recipe", "recipes_not_in_code", "wrong_result", "findings",
              "rounds_with_pending_new_criterion", "rounds_with_false_pending_old_criterion", "error")})
    print("salida:", outdir)


if __name__ == "__main__":
    main()
