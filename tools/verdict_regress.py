"""Regresion del generador de veredictos (v0.3.6): recalcula, con la logica ACTUAL de pocg/verdict.py, el veredicto de las
pasadas historicas de `rows` de v0.3.5 (que conservaban la carrera libre del commit 293f2f7) y comprueba que C9-1 ya NO sale
aprobado: debe quedar INCONCLUSO por evidencia de otro commit. No modifica la evidencia historica: escribe en
results/v036/regress_verdict/. Uso: .venv/bin/python tools/verdict_regress.py"""
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from pocg import config, verdict, ops

out = {}
ops.set_mech("rows")
for p in ("rows_pass1", "rows_pass2"):
    d = os.path.join(ROOT, "results", "v035", p)
    S = json.load(open(os.path.join(d, "summaries.json")))
    env = json.load(open(os.path.join(d, "environment.json")))
    old = json.load(open(os.path.join(d, "verdict.json")))
    new = verdict.compute(config.FULL, {k: v for k, v in S.items() if "harness_error" not in v}, current_harness=env["harness"])
    c91 = [k for k in new["criteria"] if k.startswith("C9-1")][0]
    out[p] = dict(old_C9_1=[v["status"] for k, v in old["criteria"].items() if k.startswith("C9-1")][0],
                  new_C9_1=new["criteria"][c91]["status"], new_C9_1_detail=new["criteria"][c91].get("detail"),
                  foreign_stages=new["foreign_stages"], new_overall=new["overall"])
ok = all(v["new_C9_1"] == verdict.INC and "race" in v["foreign_stages"] for v in out.values())
res = dict(test="regresion del veredicto: etapa conservada de otro commit -> INCONCLUSO", status="PASS" if ok else "FAIL", cases=out)
os.makedirs(os.path.join(ROOT, "results", "v036", "regress_verdict"), exist_ok=True)
json.dump(res, open(os.path.join(ROOT, "results", "v036", "regress_verdict", "verdict_regress.json"), "w"), indent=1, ensure_ascii=False)
print(json.dumps(res, indent=1, ensure_ascii=False))
