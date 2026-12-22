import argparse, json, os, sys, time, hashlib, datetime, traceback, shutil
from . import config, harness, stages, verdict, ops
from .harness import Run


def _v13_audit(schema):
    """V13-AUDIT global del esquema de la ejecucion (docs/DISENO_v038.md §16), en una sola instantanea de solo lectura."""
    from . import db, verify
    with db.connect(schema, "v13-audit", role="observer") as c:
        with c.transaction():
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            return [tuple(str(v) for v in r) for r in verify.run_v(c)["V13"]]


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
        ops.set_mech(a.lock_mech)
        for k, v in summaries.items():
            if v.get("lock_mech", "rows") != a.lock_mech:
                sys.exit(f"ERROR: {out} contiene la etapa {k} con lock_mech={v.get('lock_mech', 'rows')}; esta ejecucion usa {a.lock_mech}")
        if a.reuse_from:
            src = json.load(open(os.path.join(a.reuse_from, "summaries.json")))
            src_env = json.load(open(os.path.join(a.reuse_from, "environment.json")))
            for st in a.reuse_stages:
                s0 = dict(src[st])
                if s0.get("lock_mech", "rows") != a.lock_mech:
                    sys.exit(f"ERROR: no se puede conservar {st}: mecanismo distinto")
                s0["lock_mech"] = s0.get("lock_mech", "rows")
                s0["reused_from"] = dict(dir=a.reuse_from, harness=src_env.get("harness"), seeds=src_env.get("seeds"),
                                         datetime_utc=src_env.get("datetime_utc"),
                                         justification="etapa conservada (v0.3.6: solo cuenta si procede del MISMO commit y arbol limpio; si no, sus criterios quedan INCONCLUSOS)")
                summaries[st] = s0
                for fn in os.listdir(a.reuse_from):
                    if fn in (f"{st}.jsonl", f"server_log_{st}.txt") or (st == "starvation" and fn == "starvation_scripts"):
                        sp, dp = os.path.join(a.reuse_from, fn), os.path.join(out, "reused_" + fn)
                        (shutil.copytree(sp, dp, dirs_exist_ok=True) if os.path.isdir(sp) else shutil.copy2(sp, dp))
                print(f"-- etapa {st}: CONSERVADA de {a.reuse_from} (procedencia registrada)", flush=True)
            json.dump(summaries, open(sf, "w"), indent=1, default=str, ensure_ascii=False)
        env = harness.environment({"pass": pn, "seed": seed}, prof.name)
        env["lock_mech"] = a.lock_mech
        json.dump(env, open(os.path.join(out, "environment.json"), "w"), indent=1, ensure_ascii=False)
        print(f"== PoC-G perfil={prof.name} pasada={pn} seed={seed} lock_mech={a.lock_mech} -> {out}\n   {env['select_version']}", flush=True)
        run_.setup_schema()
        t0 = time.monotonic(); stopped = None
        try:
            for name, fn in stages.STAGES:
                if not stopped and os.environ.get("POCG_DEADLINE") and name not in summaries and (not a.stages or name in a.stages) \
                        and time.time() >= float(os.environ["POCG_DEADLINE"]):
                    print(f"-- etapa {name}: tiempo agotado; no se empieza (se reanudara)", flush=True); stopped = name; break
                if a.stages and name not in a.stages: continue
                if name in summaries and not a.force:
                    print(f"-- etapa {name}: ya ejecutada (se reutiliza)", flush=True); continue
                print(f"-- etapa {name}", flush=True); ts = time.monotonic()
                v13_ini = _v13_audit(run_.schema)          # v0.3.8 DR7-1: V13-INI, la etapa debe empezar limpia
                try:
                    s = fn(run_, prof, seed)
                except stages.StageIncomplete as e:      # S2: tiempo agotado entre bloques; se reanuda en el siguiente trabajo
                    print(f"   etapa {name} INCOMPLETA (se reanudara): {e}", flush=True)
                    stopped = name
                    break
                except Exception:
                    s = dict(stage=name, harness_error=traceback.format_exc()[-2000:]); print(s["harness_error"], flush=True)
                v13_end = _v13_audit(run_.schema)          # V13-AUDIT al final (las etapas que inyectan, limpian antes)
                s["v13_ini"], s["v13_end"] = len(v13_ini), len(v13_end)
                if v13_ini or v13_end:
                    msg = f"ARNES INVALIDO (DR7-1): V13 al {'comienzo' if v13_ini else 'final'} de la etapa: {(v13_ini or v13_end)[:5]}"
                    s["harness_error"] = (s.get("harness_error", "") + "\n" + msg).strip(); print(msg, flush=True)
                s["elapsed_stage_s"] = time.monotonic() - ts
                s["lock_mech"] = a.lock_mech
                s["harness"] = env["harness"]; s["seed"] = seed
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
        v = verdict.compute(prof, good, current_harness=env["harness"])
        v["lock_mech"] = a.lock_mech
        for k, s in summaries.items():
            if "harness_error" in s:
                v["overall"] = "INCONCLUSA: error del arnes en la etapa " + k; v.setdefault("harness_errors", {})[k] = s["harness_error"][-400:]
        v["wall_clock_s"] = time.monotonic() - t0
        json.dump(v, open(os.path.join(out, "verdict.json"), "w"), indent=1, ensure_ascii=False)
        open(os.path.join(out, "VERDICT.md"), "w").write(verdict.render_md(v, summaries=summaries))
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
    r.add_argument("--lock-mech", choices=["rows", "gate", "advisory"], default="rows",
                   help="mecanismo de bloqueo (v0.3.1 §3.1): rows (v0.3.4), gate (compuerta por organizacion), advisory")
    r.add_argument("--reuse-from", help="carpeta de una ejecucion anterior de la que se CONSERVAN etapas (con procedencia)")
    r.add_argument("--reuse-stages", nargs="*", default=[])
    r.set_defaults(fn=cmd_run)
    q = sp.add_parser("report"); q.add_argument("dirs", nargs="+"); q.set_defaults(fn=cmd_report)
    a = p.parse_args(); a.fn(a)


if __name__ == "__main__":
    main()
