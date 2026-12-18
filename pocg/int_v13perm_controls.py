"""Controles negativos de INT-V13-perm: demuestra que la suite FALLA cuando falta una proteccion.
Cada mutante debilita una cosa; los casos listados DEBEN dejar de ser PASS. Si alguno sigue en PASS, la prueba esta rota.
Uso: python -m pocg.int_v13perm_controls [--out DIR]"""
import argparse, datetime, json, os, subprocess, sys
from . import install, int_v13perm

NEG = ["neg-ins-active", "neg-ins-suspended", "neg-ins-removed", "neg-upd-active", "neg-upd-suspended", "neg-upd-removed",
       "neg-upd-unanon", "neg-upd-user", "neg-unknown", "neg-prof-back", "neg-prof-id", "neg-guard-on", "neg-null-assign",
       "neg-corrupt-touch"]
MUST_DETECT = {
    "no-v13": NEG + ["own-trg", "vol-check", "vol-concurrent"],
    "app-owner-member": ["byp-disable", "byp-drop-trigger", "byp-replace", "byp-alter-table", "byp-delete", "byp-truncate",
                         "role-setrole-pocg_owner", "role-member"],
    "app-replica": ["byp-replica", "own-privs"],
    "app-delete": ["byp-delete", "own-privs"],
    "fixture-owner-member": ["byp-fixture-disable", "byp-fixture-replace", "role-setrole-fixture-pocg_owner", "role-member"],
    "v13-stable": ["vol-check", "own-trg"],
}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(install.ROOT, "results", "v038_etapa1"))
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    summary, ok_all = [], True
    for mut, must in MUST_DETECT.items():
        int_v13perm.main(["--out", a.out, "--mutant", mut])
        rep = json.load(open(os.path.join(a.out, f"INT-V13-perm_MUT-{mut}.json")))
        verdict = {c["id"]: c["verdict"] for c in rep["cases"]}
        missing = [cid for cid in must if cid not in verdict]
        undetected = [cid for cid in must if verdict.get(cid) == "PASS"]
        detected = [cid for cid in must if cid in verdict and verdict[cid] != "PASS"]
        ok = not undetected and not missing and rep["overall"] == "NO APROBADO"
        ok_all &= ok
        summary.append({"mutant": mut, "suite_overall": rep["overall"], "must_detect": len(must), "detected": len(detected),
                        "undetected": undetected, "missing_cases": missing, "control": "PASS" if ok else "FAIL",
                        "verdicts_of_must": {c: verdict.get(c) for c in must}})
        print(f"{'PASS' if ok else 'FAIL':5} {mut:22} detectados {len(detected)}/{len(must)}  suite={rep['overall']}"
              + (f"  NO DETECTADOS={undetected}" if undetected else "") + (f"  FALTAN={missing}" if missing else ""))
    out = {"suite": "INT-V13-perm controles negativos", "datetime_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
           "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=install.ROOT).decode().strip(),
           "overall": "APROBADO" if ok_all else "NO APROBADO", "mutants": summary}
    with open(os.path.join(a.out, "INT-V13-perm_controles.json"), "w") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
    print("CONTROLES:", out["overall"])
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
