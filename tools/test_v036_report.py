"""Pruebas negativas (y un control positivo) del consolidado endurecido `tools/v036_report.py` (v0.3.7, H14).

Copia los archivos REALES de las dos pasadas de una bateria (por defecto results/v036, commit a7daefa) a un directorio temporal y
los ALTERA en la copia para fabricar evidencia inconsistente; la evidencia original no se toca. Cada caso declara el estado y el
codigo de salida esperados. Un caso que el consolidado no rechace como se espera es FAIL.

Uso: tools/test_v036_report.py [--source results/v036] [--expect-commit a7daefa] [--out <archivo.json>]"""
import argparse, copy, json, os, shutil, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools")); sys.path.insert(0, ROOT)
import v036_report as REP

FILES = ("verdict.json", "summaries.json", "environment.json", "mix.jsonl", "starvation.jsonl")
OTHER = "0" * 40


def stage(src, mech="advisory"):
    d = tempfile.mkdtemp(prefix="pocg-report-test-")
    for p in (1, 2):
        os.makedirs(os.path.join(d, f"{mech}_pass{p}"))
        for f in FILES:
            s = os.path.join(src, f"{mech}_pass{p}", f)
            if os.path.exists(s): shutil.copy(s, os.path.join(d, f"{mech}_pass{p}", f))
    return d


def edit(d, p, f, fn, mech="advisory"):
    path = os.path.join(d, f"{mech}_pass{p}", f)
    j = json.load(open(path)); fn(j); json.dump(j, open(path, "w"))


def _set_commit(sha):
    def f_v(j): j["tested_commit"] = sha
    def f_e(j): j["harness"]["git_commit"] = sha
    def f_s(j):
        for v in j.values():
            if isinstance(v, dict) and isinstance(v.get("harness"), dict): v["harness"]["git_commit"] = sha
    return f_v, f_e, f_s


def _first_crit(j):
    return next(iter(j["criteria"]))


CASES = []


def case(cid, desc, mutate, want_status, want_code, expect_commit=None):
    CASES.append(dict(id=cid, desc=desc, mutate=mutate, want_status=want_status, want_code=want_code, expect_commit=expect_commit))


case("P0", "control positivo: las dos pasadas reales sin alterar", lambda d: None, REP.CONS_OK, 0, "EXPECT")
case("N1-commit", "la pasada 2 declara OTRO commit (veredicto, entorno y etapas coherentes entre si)",
     lambda d: [edit(d, 2, f, fn) for f, fn in zip(("verdict.json", "environment.json", "summaries.json"), _set_commit(OTHER))],
     REP.CONS_INVALID, 2)
case("N1b-commit-esperado", "las dos pasadas son de un commit distinto del esperado", lambda d: None, REP.CONS_INVALID, 2, OTHER[:7])
case("N1c-etapa-de-otro-commit", "una etapa de la pasada 1 viene de otro commit",
     lambda d: edit(d, 1, "summaries.json", lambda j: j["race"]["harness"].__setitem__("git_commit", OTHER)), REP.CONS_INVALID, 2)
case("N1d-arbol-sucio", "una etapa de la pasada 2 viene de un arbol sucio",
     lambda d: edit(d, 2, "summaries.json", lambda j: j["mix"]["harness"].__setitem__("git_dirty", True)), REP.CONS_INVALID, 2)
case("N2-mecanismo", "la pasada 2 uso el mecanismo `rows`",
     lambda d: (edit(d, 2, "verdict.json", lambda j: j.__setitem__("lock_mech", "rows")),
                edit(d, 2, "environment.json", lambda j: j.__setitem__("lock_mech", "rows"))), REP.CONS_INVALID, 2)
case("N2b-mecanismo-incoherente", "veredicto y entorno de la pasada 1 declaran mecanismos distintos",
     lambda d: edit(d, 1, "environment.json", lambda j: j.__setitem__("lock_mech", "gate")), REP.CONS_INVALID, 2)
case("N3-falta-pasada", "falta verdict.json de la pasada 2",
     lambda d: os.remove(os.path.join(d, "advisory_pass2", "verdict.json")), REP.CONS_INVALID, 2)
case("N3b-perfil-incompleto", "la pasada 1 es de un perfil incompleto",
     lambda d: edit(d, 1, "verdict.json", lambda j: j.__setitem__("profile_complete", False)), REP.CONS_INVALID, 2)
case("N3c-criterio-ausente", "a la pasada 2 le falta un criterio",
     lambda d: edit(d, 2, "verdict.json", lambda j: j["criteria"].pop(_first_crit(j))), REP.CONS_INVALID, 2)
case("N4-criterio-rechazado", "un criterio RECHAZADO en la pasada 2 (y su veredicto global)",
     lambda d: edit(d, 2, "verdict.json", lambda j: (j["criteria"][_first_crit(j)].__setitem__("status", REP.REJ),
                                                      j.__setitem__("overall", "RECHAZADA en esta instancia local por: X"))), REP.CONS_NO, 1)
case("N4b-pasada-no-aprobada", "todos los criterios aprobados pero el veredicto global de la pasada 1 es INCONCLUSA",
     lambda d: edit(d, 1, "verdict.json", lambda j: j.__setitem__("overall", "INCONCLUSA (hay criterios inconclusos o no ejecutados)")),
     REP.CONS_NO, 1)
case("N4c-criterio-inconcluso", "un criterio INCONCLUSO en la pasada 1",
     lambda d: edit(d, 1, "verdict.json", lambda j: j["criteria"][_first_crit(j)].__setitem__("status", REP.INC)), REP.CONS_NO, 1)
case("N4d-arnes-invalido", "la validez del arnes de la pasada 2 falla",
     lambda d: edit(d, 2, "verdict.json", lambda j: j["harness_validity"].__setitem__(next(iter(j["harness_validity"])), "FALLO")),
     REP.CONS_NO, 1)
case("N5-misma-semilla", "las dos pasadas declaran la misma semilla",
     lambda d: edit(d, 2, "environment.json", lambda j: j["seeds"].__setitem__("seed", 1001)), REP.CONS_INVALID, 2)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=os.path.join(ROOT, "results", "v036"))
    ap.add_argument("--expect-commit", default="a7daefa")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    recs = []
    for cs in CASES:
        d = stage(a.source)
        try:
            cs["mutate"](d)
            exp = a.expect_commit if cs["expect_commit"] == "EXPECT" else cs["expect_commit"]
            res = REP.consolidate(d, "advisory", exp)
            code = 0 if res["status"] == REP.CONS_OK else (2 if res["status"] == REP.CONS_INVALID else 1)
            ok = res["status"] == cs["want_status"] and code == cs["want_code"]
            recs.append(dict(case=cs["id"], desc=cs["desc"], got_status=res["status"], got_code=code, want_status=cs["want_status"],
                             want_code=cs["want_code"], reasons=res["reasons"][:6], status="PASS" if ok else "FAIL"))
        except Exception as e:
            recs.append(dict(case=cs["id"], desc=cs["desc"], status="INCONCLUSIVE", error=f"{type(e).__name__}: {e}"))
        finally:
            shutil.rmtree(d, ignore_errors=True)
    out = dict(test="consolidado endurecido: pruebas negativas y control positivo", source=a.source, expect_commit=a.expect_commit,
               cases=recs, PASS=sum(r["status"] == "PASS" for r in recs), n=len(recs),
               status="PASS" if all(r["status"] == "PASS" for r in recs) else "FAIL")
    for r in recs:
        print(f"{r['status']:12} {r['case']:28} -> {r.get('got_status')} (salida {r.get('got_code')}); esperado {r.get('want_status')} ({r.get('want_code')})")
    print(f"{out['PASS']}/{out['n']} -> {out['status']}")
    if a.out:
        os.makedirs(os.path.dirname(a.out), exist_ok=True)
        json.dump(out, open(a.out, "w"), indent=1, ensure_ascii=False)
    return 0 if out["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
