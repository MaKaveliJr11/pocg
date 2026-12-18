"""v0.3.8 etapa 3: controles del modelo de estados X1 y de V13 (docs/DISENO_v038.md §13, §22.1, §22.3).

1. Mutaciones de las operaciones nuevas en las CUATRO configuraciones {guardia activa, desactivada} x {T-V13 instalado,
   desactivado}: cada mutacion debe detectarse en todas (por canales distintos). Sin mutacion, los mismos casos deben pasar.
2. R-B7-UNGUARDED: escritor concurrente del rol de operaciones SIN guardia frente a B7 (ordenes A, A', B y carrera), y el
   mismo escenario con T-V13 desactivado (MUT-V13-PERM-OFF), donde la violacion solo la detecta la auditoria posterior.
Uso: python -m pocg.v038_stage3 [--out DIR] [--reps N] [--race N]"""
import argparse, contextlib, datetime, hashlib, json, os, subprocess, sys, threading, time
import psycopg
from . import db, fixtures as F, install, integrity, verify
from .ops import B7, C8

CONFIGS = [("guard+T", True, True), ("noguard+T", False, True), ("guard+noT", True, False), ("noguard+noT", False, False)]
MUTATIONS = {   # nombre: (clase, parametros, casos que deben FALLAR)
    "MUT-B7-NOGLOBAL": (B7, {"_mut_no_global": True}, ["N-B7-23", "N-B7-24"]),
    "MUT-V13-B7": (B7, {"_mut_no_profile": True}, ["I-B7-1", "I-B7-4"]),
    "MUT-V13-C8P": (C8, {"_mut_no_profile_check": True}, ["N-C8-3"]),
    "MUT-V14-C8": (C8, {"_mut_no_activate": True}, ["I-C8-2"]),
}


@contextlib.contextmanager
def patched(cls, params):
    orig = cls.__init__
    def init(self, *a, **k):
        orig(self, *a, **k); self.p.update(params)
    cls.__init__ = init
    try:
        yield
    finally:
        cls.__init__ = orig


def _channel(rec):
    if rec["status"] == "PASS":
        return "no detectada"
    kinds = sorted({f.split(":")[0] + (":" + f.split(":")[1] if f.startswith("sqlstate") else "") for f in rec["failures"]})
    return ",".join(kinds) or rec["status"]


def mutation_matrix(reps):
    by_id = {c["id"]: c for c in integrity.CASES}
    out = []
    for cname, guard, with_v13 in CONFIGS:
        schema = "pocg_v038s3_" + hashlib.sha1(f"{cname}{time.time()}".encode()).hexdigest()[:8]
        install.install_schema(schema, with_v13=with_v13)
        rig = db.Rig(schema)
        rig.s1.close(); rig.s1 = db.Session(schema, "T1", guard=guard)
        try:
            for mname, (cls, params, cases) in [("SIN MUTACION", (None, {}, sorted({c for m in MUTATIONS.values() for c in m[2]})))] + list(MUTATIONS.items()):
                for cid in cases:
                    recs = []
                    ctx = patched(cls, params) if cls else contextlib.nullcontext()
                    with ctx:
                        for it in range(reps):
                            recs.append(integrity.run_case(rig, by_id[cid], it))
                    st = {s: sum(r["status"] == s for r in recs) for s in ("PASS", "FAIL", "INCONCLUSIVE")}
                    chans = sorted({_channel(r) for r in recs})
                    ok = (st["PASS"] == reps) if mname == "SIN MUTACION" else (st["FAIL"] == reps)
                    out.append(dict(config=cname, mutation=mname, case=cid, counts=st, channels=chans,
                                    control="PASS" if ok else "FAIL", example=recs[0]["failures"][:3]))
                    print(f"{'PASS' if ok else 'FAIL':5} {cname:12} {mname:16} {cid:10} {st}  {chans}")
        finally:
            rig.close(); install.drop_schema(schema)
    return out


# ------------------------------------------------------------------ R-B7-UNGUARDED
def _setup(schema):
    with db.connect(schema, "fx", role="fixture") as c:
        with c.transaction():
            x = F.base(c); F.make_pending_activation(c, x); F.add_invitation(c, x)
            x.O2 = F.U(); c.execute("INSERT INTO organizations VALUES (%s,'active')", (x.O2,))
    return x


def _w(schema, x):
    """W: INSERT de una membresia active de P en O2, rol pocg_app, pocg.guard = off. Devuelve (resultado, segundos, commit_ts)."""
    with db.connect(schema, "W", role="app", guard=False) as c:
        t0 = time.monotonic()
        try:
            with c.transaction():
                c.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'student','active')",
                          (F.U(), x.O2, x.prof_S1))
                xid = c.execute("SELECT pg_current_xact_id()::xid::text").fetchone()[0]
            ts = c.execute("SELECT extract(epoch FROM pg_xact_commit_timestamp(%s::xid))::float8", (xid,)).fetchone()[0]
            return "OK", time.monotonic() - t0, ts
        except psycopg.Error as e:
            return f"{e.sqlstate} {getattr(e.diag, 'constraint_name', '') or ''}".strip(), time.monotonic() - t0, None


def _v13_of(schema, x):
    """V13-AUDIT acotada al perfil del escenario (el esquema se reutiliza entre ordenes y conserva la corrupcion de los anteriores)."""
    with db.connect(schema, "v13", role="observer") as c:
        return c.execute("SELECT count(*) FROM memberships m LEFT JOIN profiles p ON p.id = m.user_id WHERE m.user_id = %s "
                         "AND m.anonymized_at IS NULL AND m.status <> 'pending' AND (p.id IS NULL OR p.account_status <> 'active')",
                         (x.prof_S1,)).fetchone()[0]


def _post(schema, x):
    with db.connect(schema, "post", role="observer") as c:
        st = (c.execute("SELECT account_status FROM profiles WHERE id=%s", (x.prof_S1,)).fetchone()[0],
              c.execute("SELECT status FROM memberships WHERE id=%s", (x.S1,)).fetchone()[0],
              c.execute("SELECT count(*) FROM memberships WHERE organization_id=%s", (x.O2,)).fetchone()[0])
    return st, _v13_of(schema, x)


def unguarded(race_reps):
    out = []
    for cname, with_v13 in (("T-V13 instalado", True), ("MUT-V13-PERM-OFF", False)):
        schema = "pocg_v038ug_" + hashlib.sha1(f"{cname}{time.time()}".encode()).hexdigest()[:8]
        install.install_schema(schema, with_v13=with_v13)
        s = db.Session(schema, "B7", guard=True)
        try:
            for order in ("A", "A'", "B"):
                x = _setup(schema)
                op = B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv, label_steps=False,
                        _hold_after_writes=(order == "A'"))
                if order == "B":
                    r7 = s.submit(op.run_all).result(60); wres = _w(schema, x)
                else:
                    s.submit(op.start).result(60)                       # HOLD antes de escribir (R2 X tomado)
                    if order == "A'":
                        s.submit(lambda c: op._advance()).result(60)    # escribe P y S sin confirmar; segunda retencion
                    wres = _w(schema, x)
                v13_after_w = _v13_of(schema, x)                        # comprobacion posterior al COMMIT de W
                if order != "B":
                    r7 = s.submit(op.finish).result(60)
                st, v13 = _post(schema, x)
                if with_v13:            # T-V13-2 rechaza a W en A y A' (sin esperar); nunca hay violacion
                    exp = dict(w="OK" if order == "B" else "23514 v13_provisioned_profile", b7="OK", after_w=0, final=0)
                else:                   # MUT-V13-PERM-OFF (DISENO_v038 §22.1): W confirma con P provisioned en A y A'
                    exp = {"A": dict(w="OK", b7="INTERNAL", after_w=1, final=1),     # B7 detecta la corrupcion previa (paso 5)
                           "A'": dict(w="OK", b7="OK", after_w=1, final=0),          # violacion transitoria hasta el COMMIT de B7
                           "B": dict(w="OK", b7="OK", after_w=0, final=0)}[order]
                exp_w = exp["w"]
                ok = (wres[0] == exp["w"] and r7["result"] == exp["b7"] and not r7["sqlstate"] and wres[1] < 2.0
                      and v13_after_w == exp["after_w"] and v13 == exp["final"])
                out.append(dict(config=cname, order=order, b7=r7["result"], b7_sqlstate=r7["sqlstate"], w=wres[0],
                                w_seconds=round(wres[1], 3), post=st, v13_after_w_commit=v13_after_w, v13_final=v13, expected=exp,
                                control="PASS" if ok else "FAIL",
                                note=("violacion confirmada por W y detectada por la auditoria" if (not with_v13 and v13_after_w) else None)))
                print(f"{'PASS' if ok else 'FAIL':5} {cname:17} orden {order:3} B7={r7['result']} W={wres[0]} ({wres[1]:.3f}s) "
                      f"V13 tras W={v13_after_w} final={v13} post={st}")
            if with_v13:   # carrera libre
                res = {"W_OK": 0, "W_23514": 0, "other": 0}; bad = []
                for it in range(race_reps):
                    x = _setup(schema)
                    op = B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv, label_steps=False)
                    bar = threading.Barrier(2); box = {}
                    def tb7():
                        bar.wait(); box["b7"] = s.submit(op.run_all).result(60)
                    def tw():
                        bar.wait(); box["w"] = _w(schema, x)
                    th = [threading.Thread(target=tb7), threading.Thread(target=tw)]
                    for t in th: t.start()
                    for t in th: t.join(60)
                    st, v13 = _post(schema, x); w = box["w"]
                    k = "W_OK" if w[0] == "OK" else ("W_23514" if w[0].startswith("23514") else "other"); res[k] += 1
                    order_ok = w[0] != "OK" or (box["b7"]["commit_ts"] is not None and w[2] is not None and box["b7"]["commit_ts"] <= w[2])
                    if box["b7"]["result"] != "OK" or v13 != 0 or k == "other" or not order_ok:
                        bad.append(dict(it=it, b7=box["b7"]["result"], w=w[0], v13=v13, order_ok=order_ok))
                ok = not bad
                out.append(dict(config=cname, order="carrera", reps=race_reps, results=res, failures=bad[:5],
                                control="PASS" if ok else "FAIL"))
                print(f"{'PASS' if ok else 'FAIL':5} {cname:17} carrera x{race_reps} {res} fallos={len(bad)}")
        finally:
            s.close(); install.drop_schema(schema)
    return out


def dr7_control():
    """DR7-1: la auditoria de comienzo/fin de etapa (__main__._v13_audit) debe ver una fila prohibida preexistente."""
    from .__main__ import _v13_audit
    schema = "pocg_v038dr7_" + hashlib.sha1(str(time.time()).encode()).hexdigest()[:8]
    install.install_schema(schema)
    try:
        clean = _v13_audit(schema)
        x = _setup(schema); m = F.U()
        install.inject_corruption(schema, [("INSERT INTO memberships (id, organization_id, user_id, role, status) "
                                            "VALUES (%s,%s,%s,'student','active')", (m, x.O2, x.prof_S1), "memberships", 1)])
        dirty = _v13_audit(schema)
        ok = clean == [] and [r[0] for r in dirty] == [str(m)]
        print(f"{'PASS' if ok else 'FAIL':5} DR7-1: auditoria limpia={clean == []}; tras inyectar ve exactamente la fila={ok}")
        return [dict(control="PASS" if ok else "FAIL", clean_before=clean, after_injection=dirty)]
    finally:
        install.drop_schema(schema)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(install.ROOT, "results", "v038_etapa3"))
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--race", type=int, default=200)
    a = ap.parse_args(argv)
    from . import ops
    ops.set_mech("advisory")   # el mecanismo de la bateria formal (la guardia vigila bloqueos de aviso)
    assert ops.MECH == "advisory"
    print("== Mutaciones en las cuatro configuraciones")
    mm = mutation_matrix(a.reps)
    print("== R-B7-UNGUARDED")
    ug = unguarded(a.race)
    print("== DR7-1")
    d7 = dr7_control()
    ok = all(r["control"] == "PASS" for r in mm + ug + d7)
    rep = {"suite": "v0.3.8 etapa 3: controles de X1/V13", "datetime_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
           "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=install.ROOT).decode().strip(),
           "target": "PostgreSQL LOCAL 16 (no es Supabase)", "overall": "APROBADO" if ok else "NO APROBADO",
           "mutation_matrix": mm, "r_b7_unguarded": ug, "dr7_control": d7}
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "V038_ETAPA3_CONTROLES.json"), "w") as f:
        json.dump(rep, f, indent=1, ensure_ascii=False, default=str)
    print("TOTAL:", rep["overall"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
