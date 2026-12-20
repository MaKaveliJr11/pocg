"""v0.3.8 etapa 4d: controles de los contratos de F1 (X4, X6, cupo excedido), C7 (H24), C1/C4 (H25, H26), C3/ARCHIVE (H26) y
TURN_END (X5) (docs/DISENO_v038.md §11.2, §14; docs/ENMIENDA_v038_4c.md E2).

Parte 1: mutaciones de la LOGICA (parametros _mut_* solo en este proceso) contra casos de integridad, guardia si/no; sin
         mutacion los mismos casos deben pasar.
Parte 2: omisiones de bloqueo SIN guardia en CON-38p/q y T-C4-ARCH/T-C3-ARCH: dano semantico (resultado o estado incorrecto)
         en cada repeticion.
Uso: python -m pocg.v038_stage4d [--out DIR] [--reps N]"""
import argparse, contextlib, datetime, hashlib, json, os, time
from . import db, det, install, integrity, ops, scenarios
from .ops import C1, C3, C4, C7, F1, ArchiveClass, TurnTerminator
from .v038_stage3 import patched, _channel
from .v038_stage4b import _semantic

MUTATIONS = {   # nombre: (clases, parametros, casos que deben FALLAR)
    "MUT-H24": ((C7,), {"_mut_h24": True}, ["H24-C7-foreign-archived"]),
    "MUT-H25-C1": ((C1,), {"_mut_h25": True}, ["H25-C1-foreign-teacher"]),
    "MUT-H25-C4": ((C4,), {"_mut_h25": True}, ["H25-C4-foreign-teacher"]),
    "MUT-H26-ARCHIVE": ((C3, ArchiveClass), {"_mut_h26_archive": True}, ["H26-C3-ist", "H26-ARCHIVE-ist"]),
    "MUT-H26-IDEM": ((C4,), {"_mut_h26_idem": True}, ["H26-C4-idem"]),
    "MUT-H26-IDEMW": ((C4,), {"_mut_h26_idemw": True}, ["H26-C4-idem"]),
    "MUT-X4-SUSP": ((F1,), {"_mut_x4_susp": True}, ["F1-X4-susp", "F1-X4-org-and-susp"]),
    "MUT-X6": ((F1,), {"_mut_x6_archived": True}, ["F1-X6-archived"]),
    "MUT-F1-CAP": ((F1,), {"_mut_f1_cap": True}, ["F1-CAP-over", "F1-CAP-pending-counts", "F1-CAP-pack-expired"]),
    "MUT-X5": ((TurnTerminator,), {"_mut_x5": True}, ["T-TE-valid"]),
}
# MUT-38P-R3 es informativa: E8a sin R3 sigue serializada con UNENROLL por R7 X de la inscripcion (la omision de R3 en E8a hace
# dano en CON-37a..e, mutacion E8a_sin_R3 de la etapa mutations).
SEM = [("MUT-38P-R3", "CON-38p", "info"), ("MUT-38Q-R4", "CON-38q", "requerida"), ("MUT-H26-R4", "T-C4-ARCH", "requerida"),
       ("MUT-H26-R4", "T-C3-ARCH", "requerida")]


def part1(reps):
    by_id = {c["id"]: c for c in integrity.CASES}
    out = []
    for cname, guard in (("guard+T", True), ("noguard+T", False)):
        schema = "pocg_v038s4d_" + hashlib.sha1(f"{cname}{time.time()}".encode()).hexdigest()[:8]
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
                    print(f"{cname:10s} {mname:16s} {cid:26s} {cnt} {'OK' if ok else 'NO OK'}", flush=True)
        finally:
            rig.close(); install.drop_schema(schema)
    return out


def part2(reps):
    schema = "pocg_v038s4ds_" + hashlib.sha1(str(time.time()).encode()).hexdigest()[:8]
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
            out.append(dict(part=2, mutation="SIN MUTACION", scenario=scn_id, ok=ok))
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
            ok = (reps_sem == reps and inc == 0) if kind == "requerida" else inc == 0
            out.append(dict(part=2, mutation=mname, scenario=scn_id, kind=kind, ok=ok, reps=reps, reps_with_semantic_damage=reps_sem,
                            inconclusive=inc, sample=sample))
            print(f"sin guardia  {mname:12s} {scn_id:10s} dano {reps_sem}/{reps} [{kind}] {'OK' if ok else 'NO OK'} {sample[:1]}", flush=True)
    finally:
        rig.close(); install.drop_schema(schema)
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out"); ap.add_argument("--reps", type=int, default=5)
    a = ap.parse_args()
    ops.set_mech("advisory")
    t0 = time.time()
    res = part1(a.reps) + part2(a.reps)
    verdict = "APROBADO" if all(r["ok"] for r in res) else "NO APROBADO"
    summary = dict(stage="v038_stage4d_controls", reps=a.reps, n=len(res), n_ok=sum(r["ok"] for r in res), verdict=verdict,
                   seconds=round(time.time() - t0, 1), when=datetime.datetime.now().isoformat(timespec="seconds"))
    print(json.dumps(summary, ensure_ascii=False))
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, "stage4d_controls.jsonl"), "w") as f:
            for r in res: f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
        with open(os.path.join(a.out, "stage4d_controls_summary.json"), "w") as f:
            json.dump(summary, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
