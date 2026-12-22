"""Etapas de la bateria. Cada etapa escribe sus lineas JSON y devuelve un resumen (dict) que alimenta el veredicto."""
import os, sys, time, threading, json
from concurrent.futures import ThreadPoolExecutor
from . import config, db, det, scenarios, deadlock, behaviors, int19, mix, starvation, cost, coverage, temporal, verify, harness
from .harness import Agg, PASS, FAIL, INCONCLUSIVE, INVALID_HARNESS, Run, ROOT


def _p(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _count_status(agg_summary):
    t = dict(n=0, PASS=0, FAIL=0, INCONCLUSIVE=0)
    for c in agg_summary.values():
        for k in t: t[k] += c[k]
    return t


def stage_behaviors(run_, prof, seed):
    rig = db.Rig(run_.schema); w = run_.writer("behaviors"); off = run_.log.offset()
    try:
        recs = behaviors.run_all(rig, run_, prof, seed)
    finally:
        rig.close()
    for r in recs: w.write(r)
    return dict(stage="behaviors", total=len(recs), PASS=sum(r["status"] == PASS for r in recs),
                FAIL=sum(r["status"] == FAIL for r in recs), INCONCLUSIVE=sum(r["status"] == INCONCLUSIVE for r in recs),
                details={r["scenario"]: r["status"] for r in recs}, log_window=(off, run_.log.offset()))


def stage_deadlock(run_, prof, seed):
    reps = 20 if prof.complete else 5
    rig = db.Rig(run_.schema); w = run_.writer("deadlock"); off = run_.log.offset(); recs = []
    try:
        for i in range(reps):
            for inv in (True, False):
                r = deadlock.run_once(rig, i, inv); w.write(r); recs.append(r)
    finally:
        rig.close()
    end = run_.log.offset()
    log_dl = run_.log.count_deadlocks(off)
    ex = run_.log.extract(off)
    open(os.path.join(run_.out_dir, "server_log_deadlock_test.txt"), "w").write("\n".join(ex) + "\n")
    inv = [r for r in recs if r["scenario"].endswith("INVERTED")]; ctl = [r for r in recs if r["scenario"].endswith("CONTROL")]
    return dict(stage="deadlock", reps=reps,
                inverted=dict(PASS=sum(r["status"] == PASS for r in inv), FAIL=sum(r["status"] == FAIL for r in inv),
                              INCONCLUSIVE=sum(r["status"] == INCONCLUSIVE for r in inv),
                              got_40P01=sum("40P01" in r["sqlstates"] for r in inv)),
                control=dict(PASS=sum(r["status"] == PASS for r in ctl), FAIL=sum(r["status"] == FAIL for r in ctl),
                             INCONCLUSIVE=sum(r["status"] == INCONCLUSIVE for r in ctl),
                             got_40P01=sum("40P01" in r["sqlstates"] for r in ctl)),
                server_log_deadlocks=log_dl, server_log_available=run_.log.ok, log_window=(off, end),
                log_matches_expected=(log_dl == reps) if run_.log.ok else None)


MUT = {
    "E8a_sin_R3": dict(name="E8a_sin_R3", skip=("R3",), required=["CON-37a", "CON-37b", "CON-37c", "CON-37d", "CON-37e", "CON-38"]),
    "E8a_sin_R4": dict(name="E8a_sin_R4", skip=("R4",), required=["CON-39"]),
}


def stage_mutations(run_, prof, seed):
    rig = db.Rig(run_.schema); w = run_.writer("mutations"); off = run_.log.offset(); out = {}
    try:
        for mname, m in MUT.items():
            res = {}
            for scn in scenarios.SCENARIOS:
                for order in "AB":
                    cell = dict(n=0, detected=0, PASS=0, FAIL=0, INCONCLUSIVE=0, kinds={})
                    for it in range(prof.mut_reps):
                        rec = det.run_det_iteration(rig, scn, order, it, mut=m, t_max=config.T_MAX_HARNESS)
                        w.write(rec)
                        cell["n"] += 1; cell[rec["status"]] += 1
                        if rec["status"] == FAIL:
                            cell["detected"] += 1
                            for f in rec["failures"]:
                                k = f.split(":")[0]; cell["kinds"][k] = cell["kinds"].get(k, 0) + 1
                    res[f"{scn.id}/{order}"] = cell
                if (scn.id in m["required"]) or True:
                    _p(f"mutacion {mname} {scn.id}: " + " ".join(f"{o}={res[f'{scn.id}/{o}']['detected']}/{res[f'{scn.id}/{o}']['n']}" for o in 'AB'))
            req = {sid: any(res[f"{sid}/{o}"]["detected"] > 0 for o in "AB") for sid in m["required"]}
            out[mname] = dict(required=req, cells=res, all_required_detected=all(req.values()))
    finally:
        rig.close()
    return dict(stage="mutations", mutations=out, M3_inverted_lock_order="ver etapa deadlock (INVERTED debe dar 40P01)",
                log_window=(off, run_.log.offset()))


def stage_deterministic(run_, prof, seed):
    rig = db.Rig(run_.schema); w = run_.writer("deterministic"); agg = Agg(); off = run_.log.offset(); t0 = time.monotonic()
    n_tot = len(scenarios.SCENARIOS) * 2 * prof.det_reps
    done = 0
    try:
        for scn in scenarios.SCENARIOS:
            for order in "AB":
                for it in range(prof.det_reps):
                    rec = det.run_det_iteration(rig, scn, order, it, t_max=config.T_MAX_HARNESS)
                    rec["seed"] = seed
                    w.write(rec); agg.add((scn.id, order), rec); done += 1
                    if done % 200 == 0:
                        _p(f"deterministic {done}/{n_tot} ({done/(time.monotonic()-t0):.1f} it/s)")
            run_.truncate()
        # suplementaria CON-38v (no cuenta como escenario de las 4.400)
        from . import ops as OPS
        for variant in ("pre", "post"):
            if OPS.MECH == "gate" and variant == "pre":
                w.write(dict(kind="det38v", scenario="CON-38v", order="pre", status="NOT_APPLICABLE",
                             note="con la compuerta TURN_END toma R0 compartido: la variante 'pre' no existe por construccion"))
                continue
            for it in range(prof.det_reps):
                rec = det.run_38v(rig, variant, it); rec["seed"] = seed
                w.write(rec); agg.add(("CON-38v", variant), rec)
        run_.truncate()
    finally:
        rig.close()
    s = agg.summary()
    main = {k: v for k, v in s.items() if not k.startswith("CON-38v")}
    return dict(stage="deterministic", reps_per_combo=prof.det_reps, combos=len(main), cells=s,
                totals=_count_status({k: v for k, v in agg.cells.items() if k[0] != "CON-38v"}),
                totals_38v=_count_status({k: v for k, v in agg.cells.items() if k[0] == "CON-38v"}),
                elapsed_s=time.monotonic() - t0, log_window=(off, run_.log.offset()),
                server_log_deadlocks=run_.log.count_deadlocks(off), server_log_lock_timeouts=run_.log.count_lock_timeouts(off))


def stage_race(run_, prof, seed, workers=2):
    w = run_.writer("race"); agg = Agg(); off = run_.log.offset(); t0 = time.monotonic()
    rigs = [db.Rig(run_.schema) for _ in range(workers)]
    n_tot = len(scenarios.SCENARIOS) * prof.race_reps; done = [0]; lk = threading.Lock()
    try:
        for scn in scenarios.SCENARIOS:
            def work(wi):
                for it in range(wi, prof.race_reps, workers):
                    rec = det.run_race_iteration(rigs[wi], scn, it, seed)
                    w.write(rec); agg.add((scn.id, "race"), rec)
                    with lk:
                        done[0] += 1
                        if done[0] % 2000 == 0:
                            _p(f"race {done[0]}/{n_tot} ({done[0]/(time.monotonic()-t0):.1f} it/s)")
            with ThreadPoolExecutor(workers) as ex:
                list(ex.map(work, range(workers)))
            run_.truncate()
    finally:
        for r in rigs: r.close()
    return dict(stage="race", reps_per_scenario=prof.race_reps, cells=agg.summary(), totals=_count_status(agg.cells),
                elapsed_s=time.monotonic() - t0, log_window=(off, run_.log.offset()),
                server_log_deadlocks=run_.log.count_deadlocks(off), server_log_lock_timeouts=run_.log.count_lock_timeouts(off), workers=workers)


def stage_mix(run_, prof, seed, wname="mix", n_runs=None, seconds=None):
    w = run_.writer(wname); off = run_.log.offset(); runs = []
    n_runs = n_runs or prof.mix_runs; seconds = seconds or prof.mix_seconds
    for i in range(n_runs):
        _p(f"mezcla {i+1}/{n_runs} ({seconds}s) [{wname}]")
        run_.truncate()            # A-1: SIEMPRE antes (ninguna etapa anterior puede dejar datos) ...
        runs.append(mix.run_mix(run_, run_.schema, seed + i, i, seconds, w))
        run_.truncate()            # ... y despues
    return dict(stage="mix", runs=[{k: r[k] for k in ("run_index", "seed", "status", "failures", "inconclusive", "invalid_harness", "precondition_rows_before_seed", "precondition_v_after_seed", "app_ops", "app_skips", "j_expire_runs", "j_expired_turns", "unexpected_results", "harness_errors", "counter_reconciliation", "sqlstates", "v_final", "v3_split_final", "elapsed_s", "j_backlog_at_stop", "j_final_run", "j_backlog_after_final_run", "j_expired_after_reference") if k in r} for r in runs],
                seconds_each=seconds, log_window=(off, run_.log.offset()),
                server_log_deadlocks=run_.log.count_deadlocks(off), server_log_lock_timeouts=run_.log.count_lock_timeouts(off))


def stage_starvation(run_, prof, seed):
    w = run_.writer("starvation"); off = run_.log.offset(); outdir = os.path.join(run_.out_dir, "starvation_scripts")
    os.makedirs(outdir, exist_ok=True); recs = []
    for W in prof.starv_ws:
        for fn, nm in ((starvation.run_e8a, "E8a"), (starvation.run_c3, "C3")):
            _p(f"inanicion {nm} W={W} ({prof.starv_attempts} intentos)")
            r = fn(run_, W, prof.starv_attempts, w, outdir)
            _p(f"  -> {r['status']} intentos={r.get('attempts')}/{r.get('attempts_planned')} p50={r.get('wait_s',{}).get('p50')} max={r.get('max_s')} bajoTmax={r.get('pct_under_tmax')}")
            recs.append({k: r.get(k) for k in ("scenario", "order", "status", "attempts", "attempts_planned", "over_tmax", "pct_under_tmax",
                                                "wait_s", "max_s", "failures", "inconclusive", "early_stop", "server_deadlocks", "results")})
            run_.truncate()
    return dict(stage="starvation", attempts_per_cell=prof.starv_attempts, t_max_s=config.T_MAX_STARVATION, cells=recs,
                log_window=(off, run_.log.offset()), server_log_deadlocks=run_.log.count_deadlocks(off))


def stage_int19(run_, prof, seed, wname="int19"):
    rig = db.Rig(run_.schema); w = run_.writer(wname)
    try:
        res = int19.run(rig, run_, seed, prof.int19_valid, w)
    finally:
        rig.close()
        run_.truncate()            # A-1: INT-19 siembra corrupciones a proposito; no deben llegar a ninguna etapa posterior
    valid = [r for r in res if r["scenario"] == "INT-19-valid"]
    corr = [r for r in res if r["scenario"].startswith("INT-19-corruption")]
    # v0.3.7: TODO registro que no sea conjunto valido ni corrupcion cuenta como comprobacion extra (antes, lista fija: una
    # comprobacion nueva que fallara quedaba fuera del veredicto sin aviso)
    extra = [r for r in res if r["scenario"] != "INT-19-valid" and not r["scenario"].startswith("INT-19-corruption")]
    st = lambda rs: dict(n=len(rs), PASS=sum(r["status"] == PASS for r in rs), FAIL=sum(r["status"] == FAIL for r in rs),
                         INCONCLUSIVE=sum(r["status"] == INCONCLUSIVE for r in rs))
    return dict(stage="int19", valid_sets=st(valid), corruptions=st(corr), extra_checks=st(extra),
                corruption_detail={r["scenario"]: r["status"] for r in corr},
                valid_sets_with_o1_case=sum(1 for r in valid if r.get("o1_expired_reserved_of_anonymized", 0) > 0))


def stage_cost(run_, prof, seed):
    w = run_.writer("cost")
    a = cost.lock_cost(run_, prof.cost_reps, w)
    b = cost.f1_degradation(run_, prof.f1_lat_reps, w)
    return dict(stage="cost", lock_cost={r["order"]: r["wait_s"] for r in a}, f1_latency={r["order"]: r["wait_s"] for r in b},
                note="solo registro; sin umbral [PENDIENTE]")


class StageIncomplete(Exception):
    """S2: la etapa se detiene ENTRE bloques porque se acaba el tiempo del trabajo (POCG_DEADLINE). No es un resultado:
    no se escribe resumen; el siguiente trabajo la reanuda desde el ultimo bloque terminado (ver _ScenResume)."""


def _deadline_passed():
    d = os.environ.get("POCG_DEADLINE")
    return bool(d) and time.time() >= float(d)


class _ScenResume:
    """S2: reanudacion por bloques de las etapas de escenarios (sin reducir repeticiones). Un bloque es (det|race, escenario) o
    (mut, mutacion). Tras cada bloque se escribe un marcador `_unit_done` en el mismo jsonl. Al reanudar: se valida que los
    marcadores sean del MISMO arbol del arnes y la misma semilla (si no, se aparta el fichero y se empieza de cero); se corta
    el fichero tras el ultimo marcador (los registros de un bloque a medias se descartan y el bloque se repite entero) y los
    registros de los bloques terminados se vuelven a sumar al agregador."""

    def __init__(self, run_, wname, stage, seed, harness_sha):
        self.path = os.path.join(run_.out_dir, f"{wname}.jsonl")
        self.stage, self.seed, self.sha = stage, seed, harness_sha
        self.done, self.records, self.muts, self.first = [], {}, {}, None
        self.elapsed = 0.0
        if not os.path.exists(self.path):
            return
        lines = open(self.path, encoding="utf-8").read().split("\n")
        keep, pending, ok = 0, [], True
        pos = 0
        for i, l in enumerate(lines):
            try:
                r = json.loads(l) if l.strip() else None
            except Exception:
                break                                   # linea cortada: lo que sigue se descarta
            if r is None:
                continue
            if r.get("kind") == "_unit_done":
                if r.get("harness") != self.sha or r.get("seed") != self.seed or r.get("stage") != self.stage:
                    ok = False; break
                self.done.append(r["unit"]); self.records[r["unit"]] = pending; pending = []
                if r.get("mut_result") is not None: self.muts[r["unit"].split(":", 1)[1]] = r["mut_result"]
                self.first = self.first or r; self.elapsed += r.get("unit_elapsed_s", 0.0)
                keep = i + 1
            else:
                pending.append(r)
        if not ok:
            os.replace(self.path, self.path + f".descartado_{int(time.time())}")
            self.done, self.records, self.muts, self.first, self.elapsed = [], {}, {}, None, 0.0
            _p(f"{stage}: marcadores de otro arbol/semilla; se empieza de cero (fichero apartado)")
            return
        open(self.path, "w", encoding="utf-8").write("".join(l + "\n" for l in lines[:keep]))
        if self.done:
            _p(f"{stage}: REANUDACION con {len(self.done)} bloques terminados; se descartan {len(pending)} registros de un bloque a medias")

    def replay(self, agg):
        for u in self.done:
            if u.startswith(("det:", "race:")):
                for r in self.records[u]:
                    agg.add((r["scenario"], r["order"]), r)


def _scen_stage(run_, prof, seed, stage, wname, extra, by_id, muts_def, workers=2):
    """Escenarios con ordenes A/B forzados (det_reps por orden), carrera libre (race_reps por escenario) y mutaciones que deben
    ser detectadas (mut_reps por orden). v0.3.6 K-1/K-2 (kscen) y v0.3.7 reinscripcion (rscen) usan este mismo metodo.
    S2: reanudable por bloques (_ScenResume) y con parada limpia entre bloques al llegar a POCG_DEADLINE."""
    from . import ops as OPS
    sha = harness.harness_version()["source_tree_sha256"]
    rs = _ScenResume(run_, wname, stage, seed, sha)
    w = run_.writer(wname); agg = Agg(); t0 = time.monotonic()
    off = rs.first["log_off"] if rs.first else run_.log.offset()
    rs.replay(agg)
    def unit_done(unit, tu, mut_result=None):
        w.write(dict(kind="_unit_done", stage=stage, unit=unit, harness=sha, seed=seed, log_off=off,
                     unit_elapsed_s=time.monotonic() - tu, mut_result=mut_result, t=time.time()))
    def gate(unit):
        if unit in rs.done:
            return False
        if _deadline_passed():
            raise StageIncomplete(f"{stage}: tiempo agotado antes del bloque {unit}")
        return True
    rig = db.Rig(run_.schema)
    try:
        for scn in extra:
            if scn.race_only:
                continue
            if not gate(f"det:{scn.id}"):
                continue
            tu = time.monotonic()
            for order in "AB":
                for it in range(prof.det_reps):
                    rec = det.run_det_iteration(rig, scn, order, it, t_max=config.T_MAX_HARNESS); rec["seed"] = seed; rec["kind"] = f"{stage}-det"
                    w.write(rec); agg.add((scn.id, order), rec)
            run_.truncate()
            unit_done(f"det:{scn.id}", tu)
            _p(f"{stage} {scn.id} det: " + json.dumps({o: agg.summary().get(f"{scn.id}/{o}") for o in "AB"}))
    finally:
        rig.close()
    rigs = [db.Rig(run_.schema) for _ in range(workers)]; lk = threading.Lock()
    try:
        for scn in extra:
            if not gate(f"race:{scn.id}"):
                continue
            tu = time.monotonic()
            def work(wi):
                for it in range(wi, prof.race_reps, workers):
                    rec = det.run_race_iteration(rigs[wi], scn, it, seed); rec["kind"] = f"{stage}-race"
                    w.write(rec)
                    with lk: agg.add((scn.id, "race"), rec)
            with ThreadPoolExecutor(workers) as ex:
                list(ex.map(work, range(workers)))
            run_.truncate()
            unit_done(f"race:{scn.id}", tu)
            _p(f"{stage} {scn.id} race: {agg.summary().get(scn.id + '/race')}")
    finally:
        for r in rigs: r.close()
    rig = db.Rig(run_.schema); muts = dict(rs.muts)
    try:
        for mname, m in muts_def.items():
            if not gate(f"mut:{mname}"):
                continue
            tu = time.monotonic()
            res = {}
            OPS.LEGACY_BYID_FROM_READ = bool(m.get("legacy_byid"))
            OPS.LEGACY_ENROLL_AS_ENROLLED = bool(m.get("legacy_enroll"))
            try:
                for sid in m["required"]:
                    scn = by_id[sid]
                    for order in "AB":
                        cell = dict(n=0, detected=0, PASS=0, FAIL=0, INCONCLUSIVE=0, kinds={})
                        for it in range(prof.mut_reps):
                            rec = det.run_det_iteration(rig, scn, order, it, mut=m, t_max=config.T_MAX_HARNESS); rec["kind"] = f"{stage}-mut"
                            w.write(rec); cell["n"] += 1; cell[rec["status"]] += 1
                            if rec["status"] == FAIL:
                                cell["detected"] += 1
                                for f in rec["failures"]:
                                    k = f.split(":")[0]; cell["kinds"][k] = cell["kinds"].get(k, 0) + 1
                        res[f"{sid}/{order}"] = cell
            finally:
                OPS.LEGACY_BYID_FROM_READ = False
                OPS.LEGACY_ENROLL_AS_ENROLLED = False
            req = {sid: any(res[f"{sid}/{o}"]["detected"] > 0 for o in "AB") for sid in m["required"]}
            muts[mname] = dict(required=req, cells=res, all_required_detected=all(req.values()))
            run_.truncate()
            unit_done(f"mut:{mname}", tu, mut_result=muts[mname])
            _p(f"{stage} mutacion {mname}: " + " ".join(f"{k}={v['detected']}/{v['n']}" for k, v in res.items()))
        run_.truncate()
    finally:
        rig.close()
    return dict(stage=stage, reps_per_order=prof.det_reps, race_reps=prof.race_reps, mut_reps=prof.mut_reps,
                race_only=[s.id for s in extra if s.race_only],
                cells=agg.summary(), totals=_count_status(agg.cells), mutations={k: muts[k] for k in muts_def if k in muts},
                elapsed_s=rs.elapsed + (time.monotonic() - t0), resumed_units=len(rs.done), log_window=(off, run_.log.offset()),
                server_log_deadlocks=run_.log.count_deadlocks(off), server_log_lock_timeouts=run_.log.count_lock_timeouts(off))


def stage_kscen(run_, prof, seed, workers=2):
    """v0.3.6 K-1/K-2 (docs/DECISIONES_v036.md): escenarios EXTRA."""
    return _scen_stage(run_, prof, seed, "kscen", "kscen", scenarios.EXTRA, scenarios.EXTRA_BY_ID, scenarios.MUT_K, workers)


def stage_rscen(run_, prof, seed, workers=2):
    """v0.3.7 reinscripcion y relaciones bajo concurrencia (docs/DECISIONES_v037.md): escenarios EXTRA_R, criterio V-R."""
    return _scen_stage(run_, prof, seed, "rscen", "rscen", scenarios.EXTRA_R, scenarios.EXTRA_R_BY_ID, scenarios.MUT_R, workers)


def stage_vscen(run_, prof, seed, workers=2):
    """v0.3.8: escenarios concurrentes de las funciones nuevas (EXTRA_V: T-REV-*, T-ORG-B7, ...; criterio V-38)."""
    return _scen_stage(run_, prof, seed, "vscen", "vscen", scenarios.EXTRA_V, scenarios.EXTRA_V_BY_ID, scenarios.MUT_V, workers)


def stage_pscen(run_, prof, seed, workers=2):
    """v0.3.7 cierre D1: R2 C de M1 frente a la escritura del perfil por B7 (escenarios EXTRA_P, criterio V-P)."""
    return _scen_stage(run_, prof, seed, "pscen", "pscen", scenarios.EXTRA_P, scenarios.EXTRA_P_BY_ID, scenarios.MUT_P, workers)


def stage_integrity(run_, prof, seed):
    """v0.3.7: casos secuenciales de reinscripcion, idempotencia, relaciones multi-tenant y TURN_END (criterio V-I)."""
    from . import integrity
    w = run_.writer("integrity"); agg = Agg(); off = run_.log.offset(); t0 = time.monotonic()
    rig = db.Rig(run_.schema)
    try:
        for cs in integrity.CASES:
            for it in range(prof.det_reps):
                rec = integrity.run_case(rig, cs, it); rec["seed"] = seed
                w.write(rec); agg.add((cs["id"], "-"), rec)
            _p(f"integrity {cs['id']}: {agg.summary().get(cs['id'] + '/-')}")
        run_.truncate()
    finally:
        rig.close()
    return dict(stage="integrity", reps=prof.det_reps, n_cases=len(integrity.CASES),
                defects={cs["id"]: cs["defect"] for cs in integrity.CASES},
                cells=agg.summary(), totals=_count_status(agg.cells), elapsed_s=time.monotonic() - t0,
                log_window=(off, run_.log.offset()), server_log_deadlocks=run_.log.count_deadlocks(off))


def stage_temporal(run_, prof, seed):
    """T-1..T-3 (v0.3.6): T-P2-1, T-P2-2, T-P2-3, T-C6-1, T-F1-1 y T-INV-1 (v0.3.8), det_reps iteraciones cada una."""
    rig = db.Rig(run_.schema); w = run_.writer("temporal"); off = run_.log.offset(); res = {}
    try:
        for fn in temporal.TESTS:
            cell = dict(n=0, PASS=0, FAIL=0, INCONCLUSIVE=0, failures={})
            name = None
            for it in range(prof.det_reps):
                r = fn(rig, it); r["seed"] = seed; w.write(r); name = r["scenario"]
                cell["n"] += 1; cell[r["status"]] += 1
                for f in r["failures"]:
                    k = f.split(":")[0]; cell["failures"][k] = cell["failures"].get(k, 0) + 1
                if it % 50 == 0: run_.truncate()
            res[name] = cell
            _p(f"temporal {name}: {cell}")
            run_.truncate()
    finally:
        rig.close()
    return dict(stage="temporal", reps=prof.det_reps, cells=res, log_window=(off, run_.log.offset()),
                server_log_deadlocks=run_.log.count_deadlocks(off))


def stage_a1reg(run_, prof, seed):
    """A-1 (v0.3.6): regresion de aislamiento de la mezcla.
    R1 stage_int19 real -> stage_mix real (1 ejecucion corta): el primer tick debe estar limpio y la precondicion cumplida.
    R2 corrupciones de INT-19 DEJADAS a proposito -> stage_mix real: stage_mix debe truncar antes; primer tick limpio.
    R3 control negativo: corrupciones dejadas y run_mix SIN truncar -> INVALID_HARNESS (nunca FAIL atribuido a operaciones).
    R4 linea de ordenes: `--stages int19 mix` con `race` REUTILIZADA de una ejecucion del MISMO commit (perfil smoke en
       subprocesos): la mezcla debe partir de invariantes limpias."""
    import subprocess
    w = run_.writer("a1reg"); off = run_.log.offset(); out = {}
    secs = 30 if prof.complete else 10

    def first_tick(wname):
        ticks = [json.loads(l) for l in open(os.path.join(run_.out_dir, f"{wname}.jsonl")) if '"mix_tick"' in l]
        return ticks[0]["v"] if ticks else None

    def chk(name, ok, detail):
        rec = dict(kind="a1reg", scenario=name, order="-", status=PASS if ok else FAIL, failures=[] if ok else [f"a1reg:{detail}"],
                   inconclusive=[], detail=detail)
        w.write(rec); out[name] = rec
    # R1
    stage_int19(run_, prof, seed, wname="a1reg_int19")
    m = stage_mix(run_, prof, seed, wname="a1reg_mix_R1", n_runs=1, seconds=secs)
    r = m["runs"][0]; ft = first_tick("a1reg_mix_R1")
    chk("A1-R1 int19 -> mix", r["status"] in (PASS, FAIL) and not r.get("invalid_harness") and ft and not any(ft.values()),
        dict(status=r["status"], first_tick=ft, precondition=r.get("precondition_rows_before_seed"), failures=r.get("failures")))
    # R2: dejar las corrupciones de INT-19 (sin el truncado de stage_int19) y llamar a stage_mix
    rig = db.Rig(run_.schema)
    try:
        int19.run(rig, run_, seed, 2, run_.writer("a1reg_int19_left"))
    finally:
        rig.close()
    left = verify.v_summary(verify.run_v(db.connect(run_.schema, "a1-chk", role="observer"), org=None))
    m = stage_mix(run_, prof, seed, wname="a1reg_mix_R2", n_runs=1, seconds=secs)
    r = m["runs"][0]; ft = first_tick("a1reg_mix_R2")
    chk("A1-R2 corrupciones dejadas -> stage_mix trunca", any(left.values()) and not r.get("invalid_harness") and ft and not any(ft.values()),
        dict(v_left_by_int19=left, status=r["status"], first_tick=ft))
    # R3: control negativo
    rig = db.Rig(run_.schema)
    try:
        int19.run(rig, run_, seed, 2, run_.writer("a1reg_int19_left"))
    finally:
        rig.close()
    r = mix.run_mix(run_, run_.schema, seed, 0, secs, run_.writer("a1reg_mix_R3"))
    run_.truncate()
    chk("A1-R3 control negativo sin truncar -> INVALID_HARNESS", r["status"] == INVALID_HARNESS and not r.get("failures"),
        dict(status=r["status"], invalid_harness=r.get("invalid_harness"), failures=r.get("failures")))
    # R4: linea de ordenes con race reutilizada del mismo commit
    base = os.path.join(run_.out_dir, "a1reg_cli")
    from . import ops as OPS
    cmd = [sys.executable, "-m", "pocg", "run", "--profile", "smoke", "--pass", "1", "--lock-mech", OPS.MECH]
    p1 = subprocess.run(cmd + ["--out", os.path.join(base, "src"), "--stages", "race"], cwd=ROOT, capture_output=True, text=True)
    p2 = subprocess.run(cmd + ["--out", os.path.join(base, "dst"), "--stages", "int19", "mix", "--reuse-from", os.path.join(base, "src"),
                               "--reuse-stages", "race"], cwd=ROOT, capture_output=True, text=True)
    try:
        ticks = [json.loads(l) for l in open(os.path.join(base, "dst", "mix.jsonl")) if '"mix_tick"' in l]
        firsts = {}
        for t in ticks: firsts.setdefault(t["run_index"], t["v"])
        runs = [json.loads(l) for l in open(os.path.join(base, "dst", "mix.jsonl")) if '"kind": "mix"' in l]
        ok = p1.returncode == 0 and p2.returncode == 0 and firsts and all(not any(v.values()) for v in firsts.values())             and all(not x.get("invalid_harness") for x in runs)
        chk("A1-R4 CLI int19 mix con race reutilizada (mismo commit)", ok,
            dict(first_ticks=firsts, statuses=[x["status"] for x in runs], rc=[p1.returncode, p2.returncode]))
    except Exception as e:
        rec = dict(kind="a1reg", scenario="A1-R4 CLI int19 mix con race reutilizada (mismo commit)", order="-", status=INCONCLUSIVE,
                   failures=[], inconclusive=[f"{type(e).__name__}: {e}", p1.stderr[-500:], p2.stderr[-500:]])
        w.write(rec); out[rec["scenario"]] = rec
    run_.truncate()
    return dict(stage="a1reg", checks={k: v["status"] for k, v in out.items()}, detail={k: v.get("detail") for k, v in out.items()},
                log_window=(off, run_.log.offset()))


def stage_coverage(run_, prof, seed):
    w = run_.writer("coverage"); off = run_.log.offset()
    s = coverage.run_stage(run_, prof, seed, w)
    s.update(stage="coverage", log_window=(off, run_.log.offset()), server_log_deadlocks=run_.log.count_deadlocks(off))
    return s


STAGES = [("behaviors", stage_behaviors), ("coverage", stage_coverage), ("deadlock", stage_deadlock), ("mutations", stage_mutations),
          ("deterministic", stage_deterministic), ("kscen", stage_kscen), ("rscen", stage_rscen), ("pscen", stage_pscen), ("vscen", stage_vscen), ("integrity", stage_integrity),
          ("temporal", stage_temporal),
          ("int19", stage_int19), ("a1reg", stage_a1reg), ("race", stage_race),
          ("mix", stage_mix), ("starvation", stage_starvation), ("cost", stage_cost)]
