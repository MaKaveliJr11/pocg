"""v0.3.8 etapa 4c: controles de la capacidad por clase, paquetes y CANCEL_PENDING (docs/ENMIENDA_v038_4c.md E2-E4).

Parte 1: mutaciones de la LOGICA (parametros _mut_* de las operaciones, solo en este proceso) contra casos de integridad, con
         la guardia activa y desactivada; sin mutacion los mismos casos deben pasar.
Parte 2: la guardia rechaza (PX001) cambiar seat_base y cambiar un paquete fuera de active -> cancelled, aun con R4^2 X tomada.
Parte 3: omision de R4^2 X en C6 SIN guardia: en T-CAP-2..4 debe producir un resultado o estado incorrecto (sobreventa) en
         cada repeticion; T-PACK-1/2 son informativas (sin R4^2 X el resultado es el de otro orden en serie, no una sobreventa).
Uso: python -m pocg.v038_stage4c [--out DIR] [--reps N]"""
import argparse, contextlib, copy, datetime, hashlib, json, os, time
import psycopg
from . import db, det, install, integrity, ops, scenarios, fixtures as F
from .ops import C6, C7, B3, B7, M1, CancelPending
from .v038_stage3 import patched, _channel
from .v038_stage4b import _semantic

CAP_OPS = (C6, C7, B3, B7, M1)
MUTATIONS = {   # nombre: (clases, parametros, casos que deben FALLAR)
    "MUT-CAP-NOCHECK": (CAP_OPS, {"_mut_cap_skip": True},
                        ["CAP-full-C6-U1", "CAP-full-C6-A3", "CAP-full-C7-new", "CAP-full-C7-react", "CAP-full-B3", "CAP-full-B7",
                         "CAP-full-M1-class", "CAP-null-C6-I1"]),
    "MUT-CAP-NOCOUNT-PENDING": (CAP_OPS, {"_mut_cap_active_only": True}, ["CAP-full-pending-counts"]),
    "MUT-CAP-IDEM": ((C6,), {"_mut_cap_idem": True}, ["N4-full-C6-I3", "N4-full-C6-A9", "N4-null-C6-U10", "N4-full-C6-U6"]),
    "MUT-CAP-OFF-BY-ONE": (CAP_OPS, {"_mut_cap_off_by_one": True}, ["CAP-full-C6-A1", "CAP-full-C7-new", "CAP-full-B7"]),
    "MUT-PACK-EXPIRY-GE": (CAP_OPS, {"_mut_pack_expiry_ge": True}, ["CAP-pack-boundary"]),
    "MUT-CANCEL-ORPHAN": ((CancelPending,), {"_mut_keep_orphan": True}, ["I-CANCEL-PENDING-orphan"]),
}
SEM = [("MUT-CAP-R4K", "T-CAP-1", "info"),   # dos C6 del mismo codigo: R6 X tambien los serializa ("MUT-CAP-R4K", "T-CAP-2", "requerida"), ("MUT-CAP-R4K", "T-CAP-3", "requerida"),
       ("MUT-CAP-R4K", "T-CAP-4", "requerida"), ("MUT-CAP-R4K", "T-PACK-1", "info"), ("MUT-CAP-R4K", "T-PACK-2", "info")]


def part1(reps):
    by_id = {c["id"]: c for c in integrity.CASES}
    out = []
    for cname, guard in (("guard+T", True), ("noguard+T", False)):
        schema = "pocg_v038s4c_" + hashlib.sha1(f"{cname}{time.time()}".encode()).hexdigest()[:8]
        install.install_schema(schema)
        rig = db.Rig(schema); rig.s1.close(); rig.s1 = db.Session(schema, "T1", guard=guard)
        try:
            plan = [("SIN MUTACION", (), None, sorted({c for m in MUTATIONS.values() for c in m[2]}))] + \
                   [(k, v[0], v[1], v[2]) for k, v in MUTATIONS.items()]
            for mname, classes, params, cases in plan:
                for cid in cases:
                    with contextlib.ExitStack() as st:
                        for cls in classes:
                            st.enter_context(patched(cls, params))
                        recs = [integrity.run_case(rig, by_id[cid], it) for it in range(reps)]
                    cnt = {s: sum(r["status"] == s for r in recs) for s in ("PASS", "FAIL", "INCONCLUSIVE")}
                    ok = cnt["PASS"] == reps if params is None else cnt["FAIL"] == reps
                    out.append(dict(part=1, config=cname, mutation=mname, case=cid, counts=cnt, ok=ok,
                                    channels=sorted({_channel(r) for r in recs}),
                                    sample_failures=next((r["failures"] for r in recs if r["failures"]), [])[:3]))
                    print(f"{cname:10s} {mname:24s} {cid:26s} {cnt} {'OK' if ok else 'NO OK'}", flush=True)
        finally:
            rig.close(); install.drop_schema(schema)
    return out


def part2():
    """Guardia activa, pocg_app con R4 X y R4^2 X tomadas: cambiar seat_base o un paquete fuera de la unica transicion -> PX001."""
    schema = "pocg_v038s4cg_" + hashlib.sha1(str(time.time()).encode()).hexdigest()[:8]
    install.install_schema(schema)
    out = []
    try:
        with install.connect_as("fixture", schema) as fx:
            x = F.base(fx); pk = F.U()
            fx.execute("INSERT INTO class_seat_packs (id, class_id, seats, status) VALUES (%s,%s,5,'active')", (pk, x.K1))
        locks = ("SELECT pocg_alock(ARRAY[pocg_akey(3,1,%s::uuid)], false), pocg_alock(ARRAY[pocg_akey(4,1,%s::uuid)], false), "
                 "pocg_alock(ARRAY[pocg_akey(4,2,%s::uuid)], false)")
        cases = [("guard-seat-base", "UPDATE classes SET seat_base = seat_base + 10 WHERE id=%s", (x.K1,), "PX001"),
                 ("guard-pack-seats", "UPDATE class_seat_packs SET seats = 50 WHERE id=%s", (pk,), "PX001"),
                 ("guard-pack-reactivate", "UPDATE class_seat_packs SET status='cancelled' WHERE id=%s", (pk,), "ok"),
                 ("guard-pack-uncancel", "UPDATE class_seat_packs SET status='active' WHERE id=%s", (pk,), "PX001"),
                 ("guard-pack-no-r4k", "INSERT INTO class_seat_packs (id, class_id, seats, status) VALUES (gen_random_uuid(), %s, 5, 'active')",
                  (x.K1,), "PX001-nolock")]
        for cid, sql, params, want in cases:
            try:
                with install.connect_as("app", schema, guard=True) as c:
                    with c.transaction():
                        if want != "PX001-nolock":
                            c.execute(locks, (x.P1, x.K1, x.K1))
                        else:
                            c.execute("SELECT pocg_alock(ARRAY[pocg_akey(4,1,%s::uuid)], true)", (x.K1,))
                        c.execute(sql, params)
                got = "ok"
            except psycopg.Error as e:
                got = e.sqlstate
            exp = "PX001" if want.startswith("PX001") else "ok"
            out.append(dict(part=2, case=cid, expected=exp, got=got, ok=(got == exp)))
            print(f"guardia {cid:24s} esperado={exp} obtenido={got} {'OK' if got == exp else 'NO OK'}", flush=True)
    finally:
        install.drop_schema(schema)
    return out


def part3(reps):
    schema = "pocg_v038s4cs_" + hashlib.sha1(str(time.time()).encode()).hexdigest()[:8]
    install.install_schema(schema)
    rig = db.Rig(schema)
    for n in ("s1", "s2"):
        getattr(rig, n).close(); setattr(rig, n, db.Session(schema, n.upper().replace("S", "T"), guard=False))
    out = []
    try:
        for scn_id in sorted({p[1] for p in SEM}):
            scn = scenarios.EXTRA_V_BY_ID[scn_id]
            recs = [det.run_det_iteration(rig, scn, o, it) for it in range(reps) for o in ("A", "B")]
            ok = all(r["status"] == "PASS" for r in recs)
            out.append(dict(part=3, mutation="SIN MUTACION", scenario=scn_id, ok=ok))
            print(f"sin guardia  SIN MUTACION  {scn_id:10s} {'OK' if ok else 'NO OK'}", flush=True)
        for mname, scn_id, kind in SEM:
            scn, mut = scenarios.EXTRA_V_BY_ID[scn_id], scenarios.MUT_V[mname]
            reps_sem, inc, sample = 0, 0, []
            for it in range(reps):
                rr = [det.run_det_iteration(rig, scn, o, it, mut=mut) for o in ("A", "B")]
                inc += sum(r["status"] == "INCONCLUSIVE" for r in rr)
                sem = [f for r in rr for f in _semantic(r)]
                if sem:
                    reps_sem += 1; sample = sample or sem[:3]
            ok = (reps_sem == reps and inc == 0) if kind == "requerida" else True
            out.append(dict(part=3, mutation=mname, scenario=scn_id, kind=kind, ok=ok, reps=reps,
                            reps_with_semantic_damage=reps_sem, inconclusive=inc, sample=sample))
            print(f"sin guardia  {mname:12s} {scn_id:10s} dano {reps_sem}/{reps} [{kind}] {'OK' if ok else 'NO OK'} {sample[:1]}",
                  flush=True)
        # Carrera libre (0-5 ms) con C6 sin R4^2 X: cuenta las iteraciones con SOBREVENTA (recuento > limite sin que el limite
        # bajara). Es probabilistica e INFORMATIVA: la ventana es de una sentencia; la demostracion determinista es part3b.
        for scn_id in ("T-CAP-2", "T-CAP-3", "T-CAP-4"):
            scn = scenarios.EXTRA_V_BY_ID[scn_id]
            v = copy.copy(scn); base_t2 = scn.t2
            v.t2 = lambda x, _b=base_t2: (lambda o: (o.skip.add("R4K"), o)[1])(_b(x))
            n_over, n_inc = 0, 0
            for it in range(RACE_N):
                r = det.run_race_iteration(rig, v, it, seed=4004)
                n_inc += r["status"] == "INCONCLUSIVE"
                n_over += any("recuento" in f and "> limite" in f for f in r["failures"])
            ok = n_inc == 0                    # informativa: la ventana es de una sentencia; la demostracion es part3b
            out.append(dict(part=3, mutation="MUT-CAP-R4K (carrera)", scenario=scn_id, kind="info", ok=ok,
                            iterations=RACE_N, oversold=n_over, inconclusive=n_inc))
            print(f"sin guardia  carrera sin R4K {scn_id:10s} sobreventa en {n_over}/{RACE_N} {'OK' if ok else 'NO OK'}", flush=True)
    finally:
        rig.close(); install.drop_schema(schema)
    return out


RACE_N = 300


def part3b():
    """Sobreventa determinista (punto de retencion A' despues de la comprobacion de capacidad, sin guardia):
    C6 comprueba (hay plaza) y se retiene ANTES de escribir; C7 de otro alumno corre en la otra sesion; C6 escribe y confirma.
    Con R4^2 X: C7 espera y despues ve la clase llena (ENTITLEMENT_LIMIT); recuento = limite.
    Sin R4^2 X en C6 (MUT-CAP-R4K): C7 no espera, entra, y C6 escribe despues -> recuento = limite + 1 (sobreventa)."""
    schema = "pocg_v038s4cb_" + hashlib.sha1(str(time.time()).encode()).hexdigest()[:8]
    install.install_schema(schema)
    out = []
    a, b = db.Session(schema, "C6", guard=False), db.Session(schema, "C7", guard=False)
    obs = db.connect(schema, "s4cb-obs", role="observer")
    fx = install.connect_as("fixture", schema)
    try:
        for name, skip, exp_c7, exp_over in (("con R4^2 X", (), "ENTITLEMENT_LIMIT", 0), ("MUT-CAP-R4K", ("R4K",), "OK", 1)):
            with fx.transaction():
                x = scenarios.s_cap()(fx)
            lim = fx.execute("SELECT seat_base FROM classes WHERE id=%s", (x.K1,)).fetchone()[0]
            c6 = C6(profile=x.PB, code=x.code, new_id=x.NB, skip=skip, label_steps=False, _hold_after_check=True)
            c7 = C7(student=x.S2, klass=x.K1, label_steps=False)
            a.submit(c6.start).result(60)
            a.submit(lambda c: c6._advance()).result(60)                     # comprobo la capacidad; retenido antes de escribir
            f7 = b.submit(c7.run_all)
            waited = False
            for _ in range(100):
                if f7.done(): break
                r = obs.execute("SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s", (b.pid,)).fetchone()
                if r and r[0] == "Lock":
                    waited = True; break
                time.sleep(0.02)
            r6 = a.submit(c6.finish).result(60); r7 = f7.result(60)
            n = fx.execute("SELECT count(*) FROM class_enrollments WHERE class_id=%s AND status IN ('pending','active')", (x.K1,)).fetchone()[0]
            over = n - lim
            ok = (r6["result"] == "OK" and not r6["sqlstate"] and r7["result"] == exp_c7 and over == exp_over
                  and waited == (not skip))
            out.append(dict(part="3b", config=name, c6=r6["result"], c7=r7["result"], c7_waited=waited, limit=lim, count=n,
                            oversold=over, expected=dict(c7=exp_c7, oversold=exp_over), ok=ok))
            print(f"A' {name:12s} C6={r6['result']} C7={r7['result']} espero={waited} recuento={n} limite={lim} "
                  f"sobreventa={over} {'OK' if ok else 'NO OK'}", flush=True)
    finally:
        for s_ in (a, b): s_.close()
        obs.close(); fx.close(); install.drop_schema(schema)
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out"); ap.add_argument("--reps", type=int, default=5)
    a = ap.parse_args()
    ops.set_mech("advisory")
    t0 = time.time()
    res = part1(a.reps) + part2() + part3(a.reps) + part3b()
    verdict = "APROBADO" if all(r["ok"] for r in res) else "NO APROBADO"
    summary = dict(stage="v038_stage4c_controls", reps=a.reps, n=len(res), n_ok=sum(r["ok"] for r in res), verdict=verdict,
                   seconds=round(time.time() - t0, 1), when=datetime.datetime.now().isoformat(timespec="seconds"))
    print(json.dumps(summary, ensure_ascii=False))
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, "stage4c_controls.jsonl"), "w") as f:
            for r in res: f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
        with open(os.path.join(a.out, "stage4c_controls_summary.json"), "w") as f:
            json.dump(summary, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
