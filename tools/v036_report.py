"""Veredicto consolidado de v0.3.6 por mecanismo (dos pasadas) y tablas de comparacion de inanicion/coste.
Lee results/v036/<mecanismo>_pass<n>/{verdict.json,summaries.json,starvation.jsonl,environment.json}.
Escribe results/v036/VERDICT.md y results/v036/comparison.json. Solo resume evidencia ya escrita: no ejecuta pruebas.
Regla de combinacion por criterio: RECHAZADO si alguna pasada lo rechaza; INCONCLUSO si alguna es inconclusa, no ejecutada
o falta una pasada; SIN FALLOS EN LA MUESTRA si alguna es muestra; APROBADO (local) solo si las dos pasadas lo aprueban."""
import json, os, sys

R = sys.argv[1] if len(sys.argv) > 1 else "results/v036"
MECHS = ["advisory"]  # v0.3.6: solo el candidato; rows y gate siguen RECHAZADOS (v0.3.5)
OK, REJ, INC, SAMPLE, NOTRUN = "APROBADO (local)", "RECHAZADO", "INCONCLUSO", "SIN FALLOS EN LA MUESTRA (no es aprobacion)", "NO EJECUTADO"


def load(m, p):
    d = os.path.join(R, f"{m}_pass{p}")
    if not os.path.exists(os.path.join(d, "verdict.json")):
        return None
    J = lambda f: json.load(open(os.path.join(d, f)))
    st = []
    if os.path.exists(os.path.join(d, "starvation.jsonl")):
        st = [json.loads(l) for l in open(os.path.join(d, "starvation.jsonl"))]
    return dict(dir=d, verdict=J("verdict.json"), summaries=J("summaries.json"), env=J("environment.json"), starv=st)


def combine(sts):
    if len(sts) < 2 or any(s is None for s in sts): return INC if not any(s == REJ for s in sts if s) else REJ
    if REJ in sts: return REJ
    if INC in sts or NOTRUN in sts: return INC
    if SAMPLE in sts: return SAMPLE
    return OK if all(s == OK for s in sts) else INC


def main():
    out, comp = [], {}
    out += ["# Veredicto PoC-G v0.3.6 (consolidado por mecanismo)", "",
            "_PostgreSQL 16.15 **local**. No es una validacion de Supabase. Generado por `tools/v036_report.py` a partir de "
            "`results/v036/*/verdict.json`; cada pasada tiene su propio `VERDICT.md` con el detalle y la procedencia de cada etapa._", "",
            "Regla: un criterio es APROBADO (local) solo si lo aprueban las **dos** pasadas (semillas 1001 y 2002); basta un rechazo "
            "para RECHAZADO; cualquier pasada inconclusa, no ejecutada o ausente da INCONCLUSO.", ""]
    for m in MECHS:
        P = [load(m, 1), load(m, 2)]
        if not any(P):
            continue
        crit_names = []
        for p in P:
            if p:
                for k in p["verdict"]["criteria"]:
                    if k not in crit_names: crit_names.append(k)
        val_names = []
        for p in P:
            if p:
                for k in p["verdict"]["harness_validity"]:
                    if k not in val_names: val_names.append(k)
        out += [f"## Mecanismo `{m}`", ""]
        out += ["| Criterio | Pasada 1 | Pasada 2 | **Consolidado** |", "|---|---|---|---|"]
        cons = {}
        for k in crit_names:
            sts = [(p["verdict"]["criteria"].get(k, {}).get("status") if p else None) for p in P]
            c = combine(sts); cons[k] = c
            out.append(f"| {k} | {sts[0] or 'sin pasada'} | {sts[1] or 'sin pasada'} | **{c}** |")
        out += ["", "| Validez del arnes | Pasada 1 | Pasada 2 |", "|---|---|---|"]
        for k in val_names:
            out.append(f"| {k} | {(P[0] or {}).get('verdict', {}).get('harness_validity', {}).get(k, 'sin pasada')} | "
                       f"{(P[1] or {}).get('verdict', {}).get('harness_validity', {}).get(k, 'sin pasada')} |")
        vals = [v for p in P if p for v in p["verdict"]["harness_validity"].values()]
        statuses = list(cons.values())
        if not all(P):
            g = "INCONCLUSA: falta una pasada"
        elif any(v != "OK" for v in vals):
            g = "ARNES NO VALIDO O INCOMPLETO para este mecanismo: " + ", ".join(sorted({k for p in P for k, v in p['verdict']['harness_validity'].items() if v != 'OK'}))
        elif REJ in statuses:
            g = "RECHAZADA por: " + "; ".join(k.split(" ")[0] for k, v in cons.items() if v == REJ)
        elif INC in statuses or NOTRUN in statuses:
            g = "INCONCLUSA por: " + "; ".join(k.split(" ")[0] for k, v in cons.items() if v in (INC, NOTRUN))
        elif SAMPLE in statuses:
            g = "SIN VEREDICTO (muestra)"
        else:
            g = "TODOS LOS CRITERIOS APROBADOS EN POSTGRESQL LOCAL (2 pasadas). No valida Supabase."
        out += ["", f"**Consolidado `{m}`:** {g}", ""]
        # tabla de inanicion
        rows = []
        for pi, p in enumerate(P, 1):
            if not p: continue
            for c in p["starv"]:
                mo = c.get("monitor") or {}
                pr = (mo.get("f1_probe") or {}).get("latency_s") or {}
                d = c.get("durations_s") or []
                rows.append(dict(mech=m, pass_=pi, cell=f"{c['scenario']} {c['order']}", status=c["status"],
                                 attempts=f"{c.get('attempts')}/{c.get('attempts_planned')}",
                                 pct=c.get("pct_under_tmax"), p50=(c.get("wait_s") or {}).get("p50"), p99=(c.get("wait_s") or {}).get("p99"),
                                 max=c.get("max_s"), early=bool(c.get("early_stop")),
                                 f1_p50=pr.get("p50"), f1_p99=pr.get("p99"), f1_max=pr.get("max"), f1_n=pr.get("n"),
                                 f1_over5=(mo.get("f1_probe") or {}).get("over_5s"),
                                 tps=mo.get("load_f1_tps"), waits=(mo.get("lock_wait_samples") or {}).get("by_wait_event"),
                                 measured=(mo.get("lock_wait_samples") or {}).get("measured_session"),
                                 deadlocks=c.get("server_deadlocks"), sqlstates=c.get("sqlstates")))
        comp.setdefault(m, {})["starvation"] = rows
        if rows:
            f = lambda x, n=3: "—" if x is None else (f"{x:.{n}f}" if isinstance(x, float) else str(x))
            out += [f"### Inanicion (C9-7) con `{m}`", "",
                    "| Pasada | Celda | Estado | Intentos | % < T_max | p50 s | p99 s | max s | F1 sonda p50 / p99 / max s (n) | F1 carga turnos/s | Esperas muestreadas (Lock) |",
                    "|---|---|---|---|---|---|---|---|---|---|---|"]
            for r in rows:
                out.append(f"| {r['pass_']} | {r['cell']} | {r['status']}{' (parada anticipada)' if r['early'] else ''} | {r['attempts']} | "
                           f"{f(r['pct'], 2)} | {f(r['p50'])} | {f(r['p99'])} | {f(r['max'], 2)} | "
                           f"{f(r['f1_p50'])} / {f(r['f1_p99'])} / {f(r['f1_max'])} ({r['f1_n'] or 0}) | {f(r['tps'], 0)} | "
                           f"{json.dumps(r['waits'] or {}, ensure_ascii=False)} |")
            out.append("")
        cost = [(pi, p["summaries"].get("cost")) for pi, p in enumerate(P, 1) if p and p["summaries"].get("cost")]
        comp[m]["cost"] = {pi: c for pi, c in cost}
        if cost:
            out += [f"### Coste (sin umbral [PENDIENTE]) con `{m}`", "",
                    "| Pasada | E8a n=1 p50 s | n=10 | n=50 | n=200 | F1 sin E8a p50 / p99 s | F1 con E8a concurrente p50 / p99 s |", "|---|---|---|---|---|---|---|"]
            for pi, c in cost:
                lc = c["lock_cost"]; fl = c["f1_latency"]
                out.append(f"| {pi} | {lc['n=1']['p50']:.4f} | {lc['n=10']['p50']:.4f} | {lc['n=50']['p50']:.4f} | {lc['n=200']['p50']:.4f} | "
                           f"{fl['sin_E8a']['p50']:.4f} / {fl['sin_E8a']['p99']:.4f} | {fl['con_E8a_concurrente']['p50']:.4f} / {fl['con_E8a_concurrente']['p99']:.4f} |")
            out.append("")
        mixes = [(pi, p["summaries"].get("mix")) for pi, p in enumerate(P, 1) if p and p["summaries"].get("mix")]
        if mixes:
            out += [f"### Mezcla 2 x 30 min con `{m}`", "", "| Pasada | Ejecucion | Semilla | Estado | Operaciones | V1..V7 | J-expire (turnos / pasadas) | A-2: pendientes con expires_at <= t_ref (FALLA si >0) | A-2: vencidos tras t_ref (registro) | Precondicion A-1 | SQLSTATE |", "|---|---|---|---|---|---|---|---|---|---|---|"]
            for pi, mx in mixes:
                for r in mx["runs"]:
                    out.append(f"| {pi} | {r['run_index']} | {r.get('seed', 'n/d')} | {r['status']} | {r.get('total_ops')} | {r.get('v_final')} | "
                               f"{r.get('j_expired_turns', 'n/d')} / {r.get('j_expire_runs', 'n/d')} | {r.get('j_backlog_after_final_run', 'n/d')} | "
                               f"{r.get('j_expired_after_reference', 'n/d')} | filas={r.get('precondition_rows_before_seed')} V={r.get('precondition_v_after_seed')} | {r.get('sqlstates')} |")
            out.append("")
    out += ["## Global PoC-G", "",
            "PoC-G **no esta aprobada** mientras algun criterio obligatorio siga RECHAZADO o INCONCLUSO para el mecanismo que se adopte. "
            "Un mecanismo con todos los criterios aprobados en local pasaria a la siguiente fase de validacion (Supabase, funciones reales); "
            "eso no equivale a aprobar PoC-G en Supabase.", ""]
    open(os.path.join(R, "VERDICT.md"), "w").write("\n".join(out) + "\n")
    json.dump(comp, open(os.path.join(R, "comparison.json"), "w"), indent=1, ensure_ascii=False, default=str)
    print("\n".join(out))


if __name__ == "__main__":
    main()
