import argparse, json, os, sys, time, hashlib, datetime, traceback
from . import config, harness, stages, verdict
from .harness import Run


def cmd_run(a):
    prof = config.PROFILES[a.profile]
    passes = [a.passn] if a.passn else list(range(1, prof.passes + 1))
    for pn in passes:
        seed = a.seed if a.seed is not None else config.SEEDS_BY_PASS.get(pn, 1000 * pn + 1)
        out = a.out or os.path.join("results", f"{a.profile}_pass{pn}_{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}")
        run_ = Run(out, seed, prof)
        summaries = {}
        sf = os.path.join(out, "summaries.json")
        if os.path.exists(sf):
            summaries = json.load(open(sf))
        env = harness.environment({"pass": pn, "seed": seed}, prof.name)
        json.dump(env, open(os.path.join(out, "environment.json"), "w"), indent=1, ensure_ascii=False)
        print(f"== PoC-G perfil={prof.name} pasada={pn} seed={seed} -> {out}\n   {env['select_version']}", flush=True)
        run_.setup_schema()
        t0 = time.monotonic()
        try:
            for name, fn in stages.STAGES:
                if a.stages and name not in a.stages: continue
                if name in summaries and not a.force:
                    print(f"-- etapa {name}: ya ejecutada (se reutiliza)", flush=True); continue
                print(f"-- etapa {name}", flush=True); ts = time.monotonic()
                try:
                    s = fn(run_, prof, seed)
                except Exception:
                    s = dict(stage=name, harness_error=traceback.format_exc()[-2000:]); print(s["harness_error"], flush=True)
                s["elapsed_stage_s"] = time.monotonic() - ts
                if name == "deterministic" or True:
                    lw = s.get("log_window")
                    if lw:
                        ex = run_.log.read_since(lw[0]) if run_.log.ok else []
                        ex = [l for l in ex if harness.LogTail.PAT.search(l)]
                        open(os.path.join(out, f"server_log_{name}.txt"), "w").write("\n".join(ex[:5000]) + "\n")
                summaries[name] = s
                json.dump(summaries, open(sf, "w"), indent=1, default=str, ensure_ascii=False)
                print(f"   etapa {name} terminada en {s['elapsed_stage_s']:.1f}s", flush=True)
        finally:
            run_.teardown(keep=a.keep_schema)
        # veredicto: solo con las etapas ejecutadas con datos reales
        good = {k: v for k, v in summaries.items() if "harness_error" not in v}
        v = verdict.compute(prof, good)
        for k, s in summaries.items():
            if "harness_error" in s:
                v["overall"] = "INCONCLUSA: error del arnes en la etapa " + k; v.setdefault("harness_errors", {})[k] = s["harness_error"][-400:]
        v["wall_clock_s"] = time.monotonic() - t0
        json.dump(v, open(os.path.join(out, "verdict.json"), "w"), indent=1, ensure_ascii=False)
        open(os.path.join(out, "VERDICT.md"), "w").write(verdict.render_md(v))
        finalize(out)
        print(verdict.render_md(v), flush=True)


def finalize(out):
    """SHA256SUMS de todos los registros crudos y resumenes (conservacion, C.11)."""
    lines = []
    for dp, _, fs in os.walk(out):
        for fn in sorted(fs):
            if fn == "SHA256SUMS": continue
            p = os.path.join(dp, fn)
            lines.append(f"{harness.sha256_file(p)}  {os.path.relpath(p, out)}")
    open(os.path.join(out, "SHA256SUMS"), "w").write("\n".join(sorted(lines, key=lambda l: l.split('  ')[1])) + "\n")


def cmd_report(a):
    rows = []
    for d in a.dirs:
        v = json.load(open(os.path.join(d, "verdict.json"))); env = json.load(open(os.path.join(d, "environment.json")))
        rows.append((d, v, env))
    print("| Carpeta | Perfil | Pasada/semilla | Veredicto |\n|---|---|---|---|")
    for d, v, env in rows:
        print(f"| {d} | {v['profile']} | {env['seeds']} | {v['overall']} |")
    full = [r for r in rows if r[1]["profile"] == "full"]
    seeds = {json.dumps(r[2]["seeds"].get("seed")) for r in full}
    ok = len(full) >= 2 and len(seeds) >= 2 and all(r[1]["overall"].startswith("APROBADA") for r in full)
    print("\nGLOBAL:", "APROBADA en PostgreSQL local (2 pasadas con semillas distintas; no valida Supabase)" if ok else
          "SIN APROBACION (faltan pasadas completas aprobadas, o hay rechazo/inconcluso)")


def main():
    p = argparse.ArgumentParser(prog="pocg")
    sp = p.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("run"); r.add_argument("--profile", choices=list(config.PROFILES), required=True)
    r.add_argument("--pass", dest="passn", type=int); r.add_argument("--seed", type=int); r.add_argument("--out")
    r.add_argument("--stages", nargs="*"); r.add_argument("--force", action="store_true"); r.add_argument("--keep-schema", action="store_true")
    r.set_defaults(fn=cmd_run)
    q = sp.add_parser("report"); q.add_argument("dirs", nargs="+"); q.set_defaults(fn=cmd_report)
    a = p.parse_args(); a.fn(a)


if __name__ == "__main__":
    main()
