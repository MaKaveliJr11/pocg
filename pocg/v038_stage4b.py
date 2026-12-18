"""v0.3.8 etapa 4b: controles de mutacion de C6 a nivel de casos de integridad (DISENO_v038 §7, §8, §22).

Cada mutacion se inyecta parcheando el constructor de C6 (solo en este proceso de prueba) y los casos que la deben
detectar se ejecutan con la guardia activa y desactivada. Sin mutacion, los mismos casos deben pasar.
Uso: python -m pocg.v038_stage4b [--out DIR] [--reps N]"""
import argparse, contextlib, datetime, hashlib, json, os, time
from . import db, install, integrity, ops
from .ops import C6
from .v038_stage3 import patched, _channel

CONFIGS = [("guard+T", True), ("noguard+T", False)]
MUTATIONS = {   # nombre: (parametros, casos que deben FALLAR)
    "MUT-USE-NULL": ({"_mut_use_null": True}, ["C6-N1-I1", "C6-N1-A1", "C6-N1-U1", "C6-N1-U7"]),
    "MUT-USE-IDEM": ({"_mut_use_idem": True}, ["C6-I3", "C6-A6", "C6-U6", "C6-U10-agotado", "I-C6-retry-U1"]),
    "MUT-USE-DOUBLE": ({"_mut_use_double": True}, ["C6-A3", "C6-U3", "C6-A2", "C6-U2"]),
    "MUT-C6-AUTO-PROMOTE": ({"_mut_auto_promote": True}, ["C6-U2", "C6-U4", "C6-U5", "I-C6-retry-U3"]),
    "MUT-C6-APPROVAL-ACTIVE": ({"_mut_approval_active": True}, ["C6-A1", "C6-A7", "I-C6-retry-A1"]),
    "MUT-C6-STATUS": ({"_mut_status": True}, ["C6-I1", "C6-A1", "C6-U1", "C6-U8"]),
    "MUT-C6-EXPIRY-GE": ({"_mut_expiry_ge": True}, ["T-CODE-boundary"]),
}


def run(reps):
    ops.set_mech("advisory")
    by_id = {c["id"]: c for c in integrity.CASES}
    out = []
    for cname, guard in CONFIGS:
        schema = "pocg_v038s4b_" + hashlib.sha1(f"{cname}{time.time()}".encode()).hexdigest()[:8]
        install.install_schema(schema)
        rig = db.Rig(schema)
        rig.s1.close(); rig.s1 = db.Session(schema, "T1", guard=guard)
        try:
            plan = [("SIN MUTACION", None, sorted({c for m in MUTATIONS.values() for c in m[1]}))] + \
                   [(k, v[0], v[1]) for k, v in MUTATIONS.items()]
            for mname, params, cases in plan:
                for cid in cases:
                    ctx = patched(C6, params) if params else contextlib.nullcontext()
                    with ctx:
                        recs = [integrity.run_case(rig, by_id[cid], it) for it in range(reps)]
                    st = {s: sum(r["status"] == s for r in recs) for s in ("PASS", "FAIL", "INCONCLUSIVE")}
                    ok = (st["PASS"] == reps) if params is None else (st["FAIL"] == reps)
                    out.append(dict(config=cname, mutation=mname, case=cid, counts=st, channels=sorted({_channel(r) for r in recs}),
                                    ok=ok, sample_failures=next((r["failures"] for r in recs if r["failures"]), [])[:3]))
                    print(f"{cname:10s} {mname:24s} {cid:22s} {st} {'OK' if ok else 'NO OK'}", flush=True)
        finally:
            rig.close(); install.drop_schema(schema)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None); ap.add_argument("--reps", type=int, default=5)
    a = ap.parse_args()
    t0 = time.time(); res = run(a.reps)
    verdict = "APROBADO" if all(r["ok"] for r in res) else "NO APROBADO"
    summary = dict(stage="v038_stage4b_controls", reps=a.reps, n=len(res), n_ok=sum(r["ok"] for r in res), verdict=verdict,
                   seconds=round(time.time() - t0, 1), when=datetime.datetime.now().isoformat(timespec="seconds"))
    print(json.dumps(summary, ensure_ascii=False))
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, "stage4b_controls.jsonl"), "w") as f:
            for r in res: f.write(json.dumps(r, ensure_ascii=False) + "\n")
        with open(os.path.join(a.out, "stage4b_controls_summary.json"), "w") as f:
            json.dump(summary, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
