"""Consolidado de DOS pasadas de la bateria formal (un mecanismo). Endurecido en v0.3.7 (hallazgos H13 y H14 de la auditoria
independiente). Solo resume evidencia ya escrita: no ejecuta pruebas. No modifica ninguna evidencia: escribe un archivo NUEVO.

Uso:  tools/v036_report.py <dir_resultados> [--mech advisory] [--expect-commit SHA] [--out-name VERDICT.md] [--no-write]
      <dir_resultados>/<mech>_pass1 y <mech>_pass2 deben contener verdict.json, summaries.json y environment.json.

Antes de combinar criterios comprueba la COHERENCIA de la evidencia (si algo falla, el consolidado es EVIDENCIA INVALIDA o
INCOMPLETA y nunca APROBADO):
  E1 las dos pasadas existen y tienen verdict.json, summaries.json y environment.json;
  E2 las dos pasadas declaran el MISMO commit probado (verdict.tested_commit == environment.harness.git_commit) y, si se
     indica, es el esperado (--expect-commit); toda etapa de summaries.json viene de ese commit con git_dirty=false;
     ninguna pasada tiene etapas ajenas (foreign_stages);
  E3 las dos pasadas usan el mecanismo esperado (verdict.lock_mech y environment.lock_mech);
  E4 perfil `full` completo en las dos; E5 semillas distintas; E6 el mismo conjunto de criterios en las dos.
Despues, regla por criterio: APROBADO (local) solo si lo aprueban las DOS pasadas; un rechazo -> RECHAZADO; cualquier otro estado
-> INCONCLUSO. Y regla global: el consolidado solo puede ser APROBADO si el veredicto GLOBAL de cada pasada es APROBADA (una pasada
no aprobada nunca produce un consolidado aprobado) y la validez del arnes es OK en las dos.
Salida: codigo 0 = consolidado aprobado en local; 1 = no aprobado (rechazado o inconcluso); 2 = evidencia invalida o incompleta.
Las cifras de la mezcla se dan por UNIDADES separadas (H13): operaciones de aplicacion, operaciones omitidas (SKIP), ejecuciones
del job J-expire y turnos expirados; para la evidencia de v0.3.6 (que solo tenia `total_ops`) se recalculan desde mix.jsonl."""
import argparse, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OK, REJ, INC, SAMPLE, NOTRUN = "APROBADO (local)", "RECHAZADO", "INCONCLUSO", "SIN FALLOS EN LA MUESTRA (no es aprobacion)", "NO EJECUTADO"
CONS_OK, CONS_NO, CONS_INVALID = "APROBADO (local)", "NO APROBADO", "EVIDENCIA INVALIDA O INCOMPLETA"


def load(R, m, p):
    d = os.path.join(R, f"{m}_pass{p}")
    need = ("verdict.json", "summaries.json", "environment.json")
    missing = [f for f in need if not os.path.exists(os.path.join(d, f))]
    if missing:
        return None, f"pasada {p}: faltan {missing} en {d}"
    J = lambda f: json.load(open(os.path.join(d, f)))
    st = [json.loads(l) for l in open(os.path.join(d, "starvation.jsonl"))] if os.path.exists(os.path.join(d, "starvation.jsonl")) else []
    mixrecs = [r for r in (json.loads(l) for l in open(os.path.join(d, "mix.jsonl"))) if r.get("kind") == "mix"] \
        if os.path.exists(os.path.join(d, "mix.jsonl")) else []
    return dict(dir=d, verdict=J("verdict.json"), summaries=J("summaries.json"), env=J("environment.json"), starv=st, mixrecs=mixrecs), None


def combine(sts):
    if len(sts) < 2 or any(s is None for s in sts):
        return REJ if REJ in sts else INC
    if REJ in sts: return REJ
    return OK if all(s == OK for s in sts) else INC


def check_evidence(P, mech, expect_commit):
    """Devuelve lista de motivos de evidencia invalida (vacia si es coherente)."""
    bad = []
    commits = []
    for i, p in enumerate(P, 1):
        v, e, S = p["verdict"], p["env"], p["summaries"]
        tc, ec = v.get("tested_commit"), (e.get("harness") or {}).get("git_commit")
        commits.append(tc)
        if not tc or tc != ec:
            bad.append(f"E2 pasada {i}: commit del veredicto {tc} != commit del entorno {ec}")
        if (e.get("harness") or {}).get("git_dirty"):
            bad.append(f"E2 pasada {i}: environment.json declara un arbol sucio")
        for st, s in S.items():
            h = (s or {}).get("harness") or ((s or {}).get("reused_from") or {}).get("harness") or {}
            if h.get("git_commit") != tc:
                bad.append(f"E2 pasada {i}: la etapa {st} viene del commit {h.get('git_commit')}, no de {tc}")
            if h.get("git_dirty"):
                bad.append(f"E2 pasada {i}: la etapa {st} viene de un arbol sucio")
        if v.get("foreign_stages"):
            bad.append(f"E2 pasada {i}: etapas ajenas {sorted(v['foreign_stages'])}")
        if v.get("lock_mech") != mech or e.get("lock_mech") != mech:
            bad.append(f"E3 pasada {i}: mecanismo {v.get('lock_mech')}/{e.get('lock_mech')} != {mech}")
        if v.get("profile") != "full" or not v.get("profile_complete"):
            bad.append(f"E4 pasada {i}: perfil {v.get('profile')} completo={v.get('profile_complete')}")
    if len(set(commits)) != 1:
        bad.append(f"E2: las pasadas son de commits distintos {commits}")
    if expect_commit and any(not (c or "").startswith(expect_commit) for c in commits):
        bad.append(f"E2: commit probado {commits} distinto del esperado {expect_commit}")
    seeds = [(p["env"].get("seeds") or {}).get("seed") for p in P]
    if None in seeds or len(set(seeds)) != 2:
        bad.append(f"E5: semillas de las pasadas {seeds} (deben existir y ser distintas)")
    crit = [set(p["verdict"]["criteria"]) for p in P]
    if crit[0] != crit[1]:
        bad.append(f"E6: conjuntos de criterios distintos (solo en 1: {sorted(crit[0] - crit[1])}; solo en 2: {sorted(crit[1] - crit[0])})")
    return bad


def mix_units(p):
    """H13: unidades separadas por ejecucion de mezcla. Usa los campos nuevos si existen; si no, recalcula desde mix.jsonl."""
    sys.path.insert(0, ROOT)
    from pocg.mix import _units
    rows = []
    recs = {r["run_index"]: r for r in p["mixrecs"]}
    for r in (p["summaries"].get("mix") or {}).get("runs", []):
        if "app_ops" in r:
            u = {k: r.get(k) for k in ("app_ops", "app_skips", "j_expire_runs", "j_expired_turns", "unexpected_results", "harness_errors")}
            u["reconciles"] = (r.get("counter_reconciliation") or {}).get("reconciles"); u["source"] = "summaries.json"
        else:
            full = recs.get(r["run_index"]) or {}
            counts = {tuple(k.split("|", 1)): v for k, v in (full.get("counts") or {}).items()}
            u = _units(counts) if counts else {}
            u = {k: u.get(k) for k in ("app_ops", "app_skips", "j_expire_runs", "j_expired_turns", "unexpected_results", "harness_errors")} | {
                "reconciles": (u.get("counter_reconciliation") or {}).get("reconciles"),
                "legacy_total_ops_mixed_units": r.get("total_ops"), "source": "recalculado de mix.jsonl (v0.3.6 solo tenia total_ops)"}
        rows.append(dict(run_index=r["run_index"], seed=r.get("seed"), status=r["status"], v_final=r.get("v_final"),
                         a2_pending=r.get("j_backlog_after_final_run"), a2_late=r.get("j_expired_after_reference"), sqlstates=r.get("sqlstates"), **u))
    return rows


def consolidate(R, mech="advisory", expect_commit=None):
    """Devuelve dict(status, reasons, per_pass, criteria, validity, mix, P). No escribe nada."""
    P, errs = [], []
    for i in (1, 2):
        p, err = load(R, mech, i)
        P.append(p)
        if err: errs.append("E1 " + err)
    res = dict(mech=mech, results_dir=R, expect_commit=expect_commit, reasons=[], per_pass={}, criteria={}, validity={}, mix={})
    if errs:
        res.update(status=CONS_INVALID, reasons=errs); return res
    bad = check_evidence(P, mech, expect_commit)
    for i, p in enumerate(P, 1):
        res["per_pass"][i] = dict(overall=p["verdict"].get("overall"), tested_commit=p["verdict"].get("tested_commit"),
                                  lock_mech=p["verdict"].get("lock_mech"), seed=(p["env"].get("seeds") or {}).get("seed"),
                                  profile=p["verdict"].get("profile"), approved=str(p["verdict"].get("overall", "")).startswith("APROBADA"))
        res["mix"][i] = mix_units(p)
    names = []
    for p in P:
        for k in p["verdict"]["criteria"]:
            if k not in names: names.append(k)
    for k in names:
        sts = [p["verdict"]["criteria"].get(k, {}).get("status") for p in P]
        res["criteria"][k] = dict(pass1=sts[0], pass2=sts[1], consolidated=combine(sts))
    for p_i, p in enumerate(P, 1):
        for k, v in p["verdict"]["harness_validity"].items():
            res["validity"].setdefault(k, {})[p_i] = v
    if bad:
        res.update(status=CONS_INVALID, reasons=bad); return res
    reasons = []
    for i, pp in res["per_pass"].items():
        if not pp["approved"]: reasons.append(f"la pasada {i} no esta aprobada globalmente: {pp['overall']}")
    for k, v in res["validity"].items():
        if any(x != "OK" for x in v.values()) or len(v) != 2: reasons.append(f"validez del arnes {k}: {v}")
    for k, c in res["criteria"].items():
        if c["consolidated"] != OK: reasons.append(f"{k.split(' ')[0]}: {c['consolidated']} ({c['pass1']} / {c['pass2']})")
    for i, rows in res["mix"].items():
        for r in rows:
            if r.get("reconciles") is False: reasons.append(f"mezcla pasada {i} run{r['run_index']}: el contador no reconcilia")
    res.update(status=CONS_OK if not reasons else CONS_NO, reasons=reasons, P=P)
    return res


def render(res):
    f = lambda x, n=3: "—" if x is None else (f"{x:.{n}f}" if isinstance(x, float) else str(x))
    m = res["mech"]
    out = [f"# Veredicto consolidado (2 pasadas) — mecanismo `{m}`", "",
           f"_Generado por `tools/v036_report.py {res['results_dir']}`. PostgreSQL **local**: no valida Supabase, RLS, Edge Functions ni "
           "produccion. Primero se comprueba la coherencia de la evidencia (E1-E6); despues, por criterio, APROBADO solo si lo aprueban las "
           "dos pasadas; y el consolidado global solo es APROBADO si cada pasada esta aprobada globalmente._", "",
           f"## Consolidado: **{res['status']}**", ""]
    if res["reasons"]:
        out += ["Motivos:", ""] + [f"- {r}" for r in res["reasons"]] + [""]
    out += ["## Resultado de CADA pasada (no es el consolidado)", "", "| Pasada | Commit probado | Mecanismo | Semilla | Perfil | Veredicto global de la pasada |",
            "|---|---|---|---|---|---|"]
    for i, pp in res["per_pass"].items():
        out.append(f"| {i} | `{str(pp['tested_commit'])[:12]}` | {pp['lock_mech']} | {pp['seed']} | {pp['profile']} | {pp['overall']} |")
    if res["criteria"]:
        out += ["", "## Criterios: pasada 1, pasada 2 y consolidado", "", "| Criterio | Pasada 1 | Pasada 2 | **Consolidado** |", "|---|---|---|---|"]
        for k, c in res["criteria"].items():
            out.append(f"| {k} | {c['pass1'] or 'sin pasada'} | {c['pass2'] or 'sin pasada'} | **{c['consolidated']}** |")
        out += ["", "| Validez del arnes | Pasada 1 | Pasada 2 |", "|---|---|---|"]
        for k, v in res["validity"].items():
            out.append(f"| {k} | {v.get(1, 'sin pasada')} | {v.get(2, 'sin pasada')} |")
    if res["mix"]:
        out += ["", "## Mezcla: magnitudes por unidad (H13)", "",
                "Operaciones de aplicacion = operaciones ejecutadas por los trabajadores (sin SKIP). Las ejecuciones del job y los turnos "
                "expirados son otras unidades y NO se suman a las operaciones.", "",
                "| Pasada | Ejecucion | Semilla | Estado | Operaciones de aplicacion | Omitidas (SKIP) | Ejecuciones de J-expire | Turnos expirados por J | "
                "Resultados inesperados | V final | A-2 pendientes (falla si >0) | A-2 vencidos tras t_ref | Reconcilia | Fuente |",
                "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        tot = dict(app=0, skip=0, jr=0, jt=0)
        for i, rows in res["mix"].items():
            for r in rows:
                out.append(f"| {i} | {r['run_index']} | {r['seed']} | {r['status']} | {f(r.get('app_ops'))} | {f(r.get('app_skips'))} | "
                           f"{f(r.get('j_expire_runs'))} | {f(r.get('j_expired_turns'))} | {f(r.get('unexpected_results'))} | {r.get('v_final')} | "
                           f"{f(r.get('a2_pending'))} | {f(r.get('a2_late'))} | {r.get('reconciles')} | {r.get('source')} |")
                for k, kk in (("app", "app_ops"), ("skip", "app_skips"), ("jr", "j_expire_runs"), ("jt", "j_expired_turns")):
                    tot[k] += r.get(kk) or 0
        out += ["", f"Totales: {tot['app']:,} operaciones de aplicacion; {tot['skip']:,} omitidas; {tot['jr']:,} ejecuciones de J-expire; "
                f"{tot['jt']:,} turnos expirados.".replace(",", "."), ""]
    for pi, p in enumerate(res.get("P") or [], 1):
        if p["starv"] and pi == 1:
            out += ["## Inanicion (C9-7)", "", "| Pasada | Celda | Estado | Intentos | % < T_max | p50 s | p99 s | max s |", "|---|---|---|---|---|---|---|---|"]
        for c in p["starv"]:
            out.append(f"| {pi} | {c['scenario']} {c['order']} | {c['status']} | {c.get('attempts')}/{c.get('attempts_planned')} | "
                       f"{f(c.get('pct_under_tmax'), 2)} | {f((c.get('wait_s') or {}).get('p50'))} | {f((c.get('wait_s') or {}).get('p99'))} | {f(c.get('max_s'), 2)} |")
    out += ["", "## Alcance", "", "Un consolidado APROBADO (local) significa: los criterios definidos se cumplen en una instancia PostgreSQL 16 local "
            "con el codigo de prueba de ese commit. No es una validacion en Supabase ni de las funciones de produccion.", ""]
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("results", nargs="?", default="results/v036")
    ap.add_argument("--mech", default="advisory")
    ap.add_argument("--expect-commit")
    ap.add_argument("--out-name", default="VERDICT.md")
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args(argv)
    res = consolidate(a.results, a.mech, a.expect_commit)
    md = render(res)
    if not a.no_write:
        out = os.path.join(a.results, a.out_name)
        if os.path.exists(out) and a.out_name == "VERDICT.md" and not os.environ.get("POCG_OVERWRITE_VERDICT"):
            print(f"[v036_report] {out} ya existe: no se sobrescribe (evidencia historica). Usa --out-name.", file=sys.stderr)
        else:
            open(out, "w").write(md)
            json.dump({k: v for k, v in res.items() if k != "P"}, open(os.path.splitext(out)[0] + ".json", "w"), indent=1, ensure_ascii=False, default=str)
    print(md)
    return 0 if res["status"] == CONS_OK else (2 if res["status"] == CONS_INVALID else 1)


if __name__ == "__main__":
    sys.exit(main())
