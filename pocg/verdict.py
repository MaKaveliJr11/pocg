"""Veredicto por criterio de C.9 a partir de los resumenes de etapa. Nunca declara aprobacion con un perfil incompleto,
con iteraciones inconclusas o con un arnes que no supera sus pruebas de validez."""
import json

OK, REJ, INC, SAMPLE, NOTRUN, INVALID = "APROBADO (local)", "RECHAZADO", "INCONCLUSO", "SIN FALLOS EN LA MUESTRA (no es aprobacion)", "NO EJECUTADO", "ARNES INVALIDO"


def _grade(fails, incons, complete, ran=True, detail="", invalid=None):
    if not ran: return dict(status=NOTRUN, detail=detail)
    if fails: return dict(status=REJ, fails=fails, detail=detail)
    if invalid: return dict(status=INVALID, invalid=invalid, detail=detail)
    if incons: return dict(status=INC, inconclusive=incons, detail=detail)
    if not complete: return dict(status=SAMPLE, detail=detail)
    return dict(status=OK, detail=detail)


def _fail_kinds(cells, kinds):
    n = 0
    for c in cells.values():
        for k in kinds: n += c["failures"].get(k, 0)
    return n


def _sql_count(cells, code):
    return sum(c["sqlstates"].get(code, 0) for c in cells.values())


# Criterios que dependen de cada etapa (v0.3.6: una etapa con evidencia de OTRO commit deja INCONCLUSOS los suyos).
DEPENDS = {
    "deterministic": ["C9-1", "C9-2", "C9-3", "C9-4", "C9-5"], "race": ["C9-1", "C9-3"], "mix": ["C9-3", "Mezcla"],
    "starvation": ["C9-3", "C9-7"], "int19": ["C9-6"], "coverage": ["V-ADV-1", "V-ADV-2", "V-ADV-3"],
    "kscen": ["V-K1", "V-K2"], "temporal": ["V-T"], "a1reg": ["V-A1"],
    "rscen": ["V-R"], "pscen": ["V-P"], "vscen": ["V-38"], "integrity": ["V-I"],
}


def foreign_stages(S, current):
    """Etapas cuya evidencia NO procede del codigo actual: conservadas de otro commit, de un arbol sucio o de un arnes con otro
    hash. `current`: dict harness (git_commit, git_dirty, source_tree_sha256) de esta ejecucion. Devuelve {etapa: motivo}."""
    out = {}
    for k, v in S.items():
        h = (v.get("reused_from") or {}).get("harness") if v.get("reused_from") else v.get("harness")
        if not isinstance(h, dict) or not current:
            if v.get("reused_from"): out[k] = "etapa conservada sin procedencia verificable"
            continue
        if h.get("git_dirty"):
            out[k] = "evidencia de un arbol de trabajo sucio"
        elif h.get("source_tree_sha256") != current.get("source_tree_sha256"):
            out[k] = f"evidencia de otro arbol del arnes (commit {str(h.get('git_commit'))[:10]}), no del probado {str(current.get('git_commit'))[:10]}"
        elif v.get("reused_from") and h.get("git_commit") != current.get("git_commit"):
            out[k] = f"etapa conservada del commit {str(h.get('git_commit'))[:10]}, no del commit probado {str(current.get('git_commit'))[:10]}"
        # S2 (2026-12-23): una etapa ejecutada en esta misma carpeta por un trabajo anterior (bateria por trozos) con el MISMO
        # arbol del arnes (pocg/, sql/, scripts/) es evidencia del codigo probado aunque el commit difiera (p. ej. un cambio solo
        # en ci/ o docs/ entre trozos). El commit de cada etapa queda registrado en su resumen y en la tabla de procedencia.
    return out


def compute(prof, S, current_harness=None):
    """S: dict stage -> resumen. Devuelve dict con criterios, validez del arnes y veredicto global.
    v0.3.6: una etapa con evidencia de otro commit (o arbol sucio) NO cuenta: sus criterios quedan INCONCLUSOS con el motivo
    (corrige la incoherencia historica de C9-1 con `rows`, que se aprobaba con una carrera conservada de otro commit)."""
    foreign = foreign_stages(S, current_harness)
    S = {k: v for k, v in S.items() if k not in foreign}
    det_, race, mix, starv, i19 = (S.get(k) for k in ("deterministic", "race", "mix", "starvation", "int19"))
    cells = {}
    for st in (det_, race):
        if st: cells.update({f"{st['stage']}:{k}": v for k, v in st["cells"].items() if not k.startswith("CON-38v")})
    det_cells = {k: v for k, v in cells.items() if k.startswith("deterministic:")}
    all_cells = cells
    # 38v tambien cuenta para invariantes (suplementaria)
    v38 = {k: v for k, v in (det_["cells"] if det_ else {}).items() if k.startswith("CON-38v")}
    inc_total = lambda st: (st["totals"]["INCONCLUSIVE"] if st else 0)
    incons = inc_total(det_) + inc_total(race) + (det_["totals_38v"]["INCONCLUSIVE"] if det_ else 0)
    complete_det = bool(det_) and prof.complete and det_["reps_per_combo"] >= 200 and det_["combos"] == 22
    complete_race = bool(race) and prof.complete and race["reps_per_scenario"] >= 10000

    crit = {}
    # --- validez del arnes
    validity = {}
    b = S.get("behaviors"); d = S.get("deadlock"); m = S.get("mutations")
    validity["C1_comportamientos"] = ("NO EJECUTADO" if not b else ("OK" if b["PASS"] == b["total"] else "FALLO"))
    if d:
        ok = (d["inverted"]["got_40P01"] == d["reps"] and d["inverted"]["PASS"] == d["reps"] and d["control"]["got_40P01"] == 0
              and d["control"]["PASS"] == d["reps"] and (d["log_matches_expected"] in (True, None)))
        validity["deadlock_deliberado_40P01"] = "OK" if ok else "FALLO"
    else:
        validity["deadlock_deliberado_40P01"] = "NO EJECUTADO"
    if m:
        for mn, r in m["mutations"].items():
            validity[f"mutacion_{mn}"] = "OK" if r["all_required_detected"] else "FALLO (mutacion no detectada)"
    else:
        validity["mutaciones"] = "NO EJECUTADO"
    harness_valid = all(v == "OK" for v in validity.values())
    harness_ran = all(v != "NO EJECUTADO" for v in validity.values())

    ran_det = det_ is not None or race is not None
    inv_fail = _fail_kinds(all_cells, ["invariant"]) + _fail_kinds(v38, ["invariant"])
    crit["C9-1 invariantes V1-V4,V6 y V5 (CON-36..40, ambos ordenes y carrera libre)"] = _grade(
        inv_fail, incons, complete_det and complete_race, ran_det,
        f"iteraciones con violacion={inv_fail}")
    lock_fail = _fail_kinds(det_cells, ["expected_lock_absent"]) if det_ else 0
    exp = sum(c["locks_expected"] for c in det_cells.values()); obs = sum(c["locks_observed"] for c in det_cells.values())
    crit["C9-2 bloqueo esperado observado en el 100% de deterministas"] = _grade(lock_fail, inc_total(det_), complete_det, det_ is not None,
                                                                                 f"observado {obs}/{exp}")
    dl = (_sql_count(all_cells, "40P01") + (sum(r["sqlstates"].get("40P01", 0) for r in mix["runs"]) if mix else 0)
          + (sum(c.get("sqlstates", []).count("40P01") for c in starv["cells"]) if starv else 0))
    dl_log = sum((st or {}).get("server_log_deadlocks", 0) or 0 for st in (det_, race, mix, starv))
    # C9-3 exige 0 interbloqueos en TODAS las ejecuciones normales (deterministas, carrera, mezcla e inanicion) del perfil
    # completo. Una celda de inanicion detenida antes de tiempo o con un intento terminado por el arnes NO es una ejecucion
    # normal completa: sus intentos restantes no se ejecutaron, de modo que C9-3 queda INCONCLUSO (nunca aprobado).
    missing = []
    if not complete_det: missing.append("deterministas incompletas o no ejecutadas")
    if not complete_race: missing.append("carrera libre incompleta o no ejecutada")
    if not (mix and prof.complete and mix["seconds_each"] >= 1800 and len(mix["runs"]) == 2): missing.append("mezcla 2 x 30 min no ejecutada")
    if not starv: missing.append("inanicion no ejecutada")
    else:
        for c in starv["cells"]:
            if c.get("early_stop") or c["attempts"] != c["attempts_planned"] or not prof.complete:
                missing.append(f"{c['scenario']} {c['order']}: {c['attempts']}/{c['attempts_planned']} intentos ejecutados")
    inc_c93 = list(range(incons)) and [f"{incons} iteraciones inconclusas en deterministas/carrera"]
    inc_c93 += [f"mezcla run{r['run_index']} inconclusa" for r in (mix["runs"] if mix else []) if r["status"] == "INCONCLUSIVE"]
    inc_c93 += [f"{c['scenario']} {c['order']} inconclusa" for c in (starv["cells"] if starv else []) if c["status"] == "INCONCLUSIVE"]
    if prof.complete and missing and (mix or starv):
        inc_c93 += ["faltan ejecuciones normales: " + "; ".join(missing)]
    crit["C9-3 0 interbloqueos (40P01) en todas las ejecuciones normales"] = _grade(
        dl + dl_log, inc_c93, not missing, ran_det,
        f"40P01 por SQLSTATE={dl}; 'deadlock detected' en log del servidor (ventanas de etapas normales)={dl_log}"
        + (f"; FALTAN: {'; '.join(missing)}" if missing else ""))
    t55 = _sql_count(det_cells, "55P03") if det_ else 0
    crit["C9-4 0 errores 55P03 en deterministas"] = _grade(t55, inc_total(det_), complete_det, det_ is not None, f"55P03={t55}")
    mism = _fail_kinds(det_cells, ["result_mismatch", "post", "commit_order", "sqlstate"]) if det_ else 0
    crit["C9-5 resultado de cada orden coincide con la tabla de C.6 (D-1 y D-3 aprobadas; D-2 y D-4 declaradas)"] = _grade(
        mism, inc_total(det_), complete_det, det_ is not None, f"discrepancias={mism}")
    if i19:
        f = i19["valid_sets"]["FAIL"] + i19["corruptions"]["FAIL"] + i19["extra_checks"]["FAIL"]
        inc = i19["valid_sets"]["INCONCLUSIVE"] + i19["corruptions"]["INCONCLUSIVE"] + i19["extra_checks"]["INCONCLUSIVE"]
        comp = prof.complete and i19["valid_sets"]["n"] >= 20 and i19["corruptions"]["n"] == 5
        crit["C9-6 INT-19: detecta las 5 corrupciones y 0 hallazgos con datos validos"] = _grade(f, inc, comp, True, json.dumps(i19["corruption_detail"]))
    else:
        crit["C9-6 INT-19: detecta las 5 corrupciones y 0 hallazgos con datos validos"] = _grade(0, 0, False, False)
    if starv:
        cellstat = [c for c in starv["cells"]]
        f = [f"{c['scenario']} {c['order']}" for c in cellstat if c["status"] == "FAIL"]
        i = [f"{c['scenario']} {c['order']}" for c in cellstat if c["status"] == "INCONCLUSIVE"]
        comp = prof.complete and all(c["attempts"] == c["attempts_planned"] == 1000 for c in cellstat) and len(cellstat) == 6
        crit["C9-7 inanicion de E8a y C3: >=99,9% < T_max y ninguno sin completar en 60 s"] = _grade(
            f, i, comp, True, "; ".join(f"{c['scenario']} {c['order']}: {c['attempts']}/{c['attempts_planned']} intentos, bajo T_max={c['pct_under_tmax']:.2f}%, max={c['max_s']:.2f}s" + (" [parada anticipada: rechazo inevitable]" if c.get("early_stop") else "") for c in cellstat if c.get("max_s") is not None))
    else:
        crit["C9-7 inanicion de E8a y C3: >=99,9% < T_max y ninguno sin completar en 60 s"] = _grade(0, 0, False, False)
    if mix:
        mf = [r for r in mix["runs"] if r["status"] == "FAIL"]; mi = [r for r in mix["runs"] if r["status"] == "INCONCLUSIVE"]
        mv = [r for r in mix["runs"] if r["status"] == "INVALID_HARNESS"]
        crit["Mezcla de operaciones (C.10): 2 ejecuciones"] = _grade([f"run{r['run_index']}: {r.get('failures')}" for r in mf], [r["run_index"] for r in mi],
                                                                    prof.complete and mix["seconds_each"] >= 1800 and len(mix["runs"]) == 2, True,
                                                                    "; ".join(f"run{r['run_index']}: operaciones de aplicacion={r.get('app_ops', 'n/d')} (omitidas SKIP={r.get('app_skips', 'n/d')}) V={r.get('v_final')} J-expire: {r.get('j_expire_runs', 'n/d')} ejecuciones del job, {r.get('j_expired_turns', 'n/d')} turnos expirados; A-2 pendientes<=t_ref={r.get('j_backlog_after_final_run')} vencidos tras t_ref={r.get('j_expired_after_reference')}; precondicion A-1 filas={sum((r.get('precondition_rows_before_seed') or {}).values())} V={r.get('precondition_v_after_seed')}" for r in mix["runs"]),
                                                                    invalid=[f"run{r['run_index']}: {r.get('invalid_harness')}" for r in mv])
    else:
        crit["Mezcla de operaciones (C.10): 2 ejecuciones"] = _grade(0, 0, False, False)

    # ---- verificaciones adicionales del protocolo de aviso (2026-12-16 08:05). NO son criterios de C.9 (que no cambian),
    # pero son obligatorias para el mecanismo advisory: un fallo rechaza el mecanismo; si no se ejecutan, queda inconcluso.
    from . import ops as OPS
    cov = S.get("coverage")
    if OPS.MECH == "advisory":
        okst = lambda d: d and d["FAIL"] == 0 and d["INCONCLUSIVE"] == 0 and d["n"] > 0
        incst = lambda d: d and d["INCONCLUSIVE"] > 0
        if not cov or not cov.get("applicable"):
            for k in ("V-ADV-1 cobertura del protocolo (matriz, auditoria pg_locks, omisiones, guardia de escritura)",
                      "V-ADV-2 bloqueos transaccionales (COMMIT, ROLLBACK, error, excepcion, cancelacion, terminacion)",
                      "V-ADV-3 colisiones de clave (sin perdida de exclusion, sin corrupcion, sin interbloqueo)"):
                crit[k] = _grade(0, 0, False, False)
        else:
            parts = [cov["static"], cov["audit_positive"], cov["audit_negative"]]
            f = [n for n, d in zip(("estatica", "auditoria", "omisiones"), parts) if d["FAIL"]]
            if cov["guard_detected"] < cov["guard_expected"]: f.append("guardia")
            i = [n for n, d in zip(("estatica", "auditoria", "omisiones"), parts) if d["INCONCLUSIVE"]]
            crit["V-ADV-1 cobertura del protocolo (matriz, auditoria pg_locks, omisiones, guardia de escritura)"] = _grade(
                f, i, prof.complete, True,
                f"auditoria completa {cov['audit_positive']['PASS']}/{cov['audit_positive']['n']}; omisiones detectadas "
                f"{cov['audit_negative']['PASS']}/{cov['audit_negative']['n']}; guardia {cov['guard_detected']}/{cov['guard_expected']} esperadas")
            t = cov["tx"]
            crit["V-ADV-2 bloqueos transaccionales (COMMIT, ROLLBACK, error, excepcion, cancelacion, terminacion)"] = _grade(
                [k for k, v in cov["tx_detail"].items() if v == "FAIL"], [k for k, v in cov["tx_detail"].items() if v == "INCONCLUSIVE"],
                prof.complete, True, f"{t['PASS']}/{t['n']}; {cov.get('tx5_implication')}")
            cs = cov["collisions_scenarios"]
            cf = [f"{sid}:{k}" for sid, cells in cs.items() for k, d in cells.items() if d.get("FAIL", 0)]
            ci = [f"{sid}:{k}" for sid, cells in cs.items() for k, d in cells.items() if d.get("INCONCLUSIVE", 0)]
            if cov["collisions_static"]["FAIL"]: cf.append("COL-0/COL-2")
            if cov["collisions_deadlock"]["FAIL"]: cf.append("COL-4")
            if cov["collisions_deadlock"]["INCONCLUSIVE"]: ci.append("COL-4")
            crit["V-ADV-3 colisiones de clave (sin perdida de exclusion, sin corrupcion, sin interbloqueo)"] = _grade(
                cf, ci, prof.complete, True, f"escenarios {cs}; COL-4 {cov.get('col4')}")
        # ---- v0.3.6: criterios nuevos obligatorios (no cambian C.9)
        ks = S.get("kscen")
        for cid, label, sids in (("V-K1", "V-K1 E8a NOT_FOUND bloquea por parametro (K1-NF A/B, carrera, mutacion)", ["K1-NF"]),
                                 ("V-K2", "V-K2 alta/reactivacion de membresias (K2-1, K2-1b, K2-2 A/B, carrera, mutaciones)", ["K2-1", "K2-1b", "K2-2"])):
            if not ks:
                crit[label] = _grade(0, 0, False, False); continue
            cells = {k: v for k, v in ks["cells"].items() if k.split("/")[0] in sids}
            f = [f"{k}: {v['failures']}" for k, v in cells.items() if v["FAIL"]]
            i = [k for k, v in cells.items() if v["INCONCLUSIVE"]]
            muts = {mn: m for mn, m in ks["mutations"].items() if any(r in sids for r in m["required"])}
            inval = [mn for mn, m in muts.items() if not m["all_required_detected"]]
            comp = prof.complete and ks["reps_per_order"] >= 200 and ks["race_reps"] >= 10000 and all(
                f"{sid}/{o}" in cells for sid in sids for o in ("A", "B", "race"))
            crit[label] = _grade(f, i, comp, True, f"celdas={ {k: (v['PASS'], v['n']) for k, v in cells.items()} }; mutaciones detectadas="
                                 f"{ {mn: m['all_required_detected'] for mn, m in muts.items()} }", invalid=inval and [f"mutacion no detectada: {inval}"])
        # ---- v0.3.7: reinscripcion bajo concurrencia (V-R) y casos secuenciales de integridad (V-I)
        rs = S.get("rscen")
        label = "V-R reinscripcion y relaciones bajo concurrencia (UNENROLL vs C6/C7/B3/B7, dos reinscripciones, E8a vs reactivacion, ids de otra organizacion)"
        if not rs:
            crit[label] = _grade(0, 0, False, False)
        else:
            from . import scenarios as _SC
            sids = [x.id for x in _SC.EXTRA_R]
            cells = {k: v for k, v in rs["cells"].items() if k.split("/")[0] in sids}
            f = [f"{k}: {v['failures']}" for k, v in cells.items() if v["FAIL"]]
            i = [k for k, v in cells.items() if v["INCONCLUSIVE"]]
            inval = [mn for mn, m in rs["mutations"].items() if not m["all_required_detected"]]
            need = [f"{x.id}/{o}" for x in _SC.EXTRA_R for o in (("race",) if x.race_only else ("A", "B", "race"))]
            comp = (prof.complete and rs["reps_per_order"] >= 200 and rs["race_reps"] >= 10000 and all(k in cells for k in need)
                    and set(rs["mutations"]) == set(_SC.MUT_R))
            crit[label] = _grade(f, i, comp, True, f"celdas={ {k: (v['PASS'], v['n']) for k, v in cells.items()} }; mutaciones detectadas="
                                 f"{ {mn: m['all_required_detected'] for mn, m in rs['mutations'].items()} }",
                                 invalid=inval and [f"mutacion no detectada: {inval}"])
        # ---- v0.3.7 cierre D1: R2 C de M1 frente a la escritura del perfil (V-P)
        ps = S.get("pscen")
        label = "V-P R2 de M1 frente a la escritura del perfil (B7 vs M1, ordenes A/B, carrera, mutacion sin R2)"
        if not ps:
            crit[label] = _grade(0, 0, False, False)
        else:
            from . import scenarios as _SC
            sids = [x.id for x in _SC.EXTRA_P]
            cells = {k: v for k, v in ps["cells"].items() if k.split("/")[0] in sids}
            f = [f"{k}: {v['failures']}" for k, v in cells.items() if v["FAIL"]]
            i = [k for k, v in cells.items() if v["INCONCLUSIVE"]]
            inval = [mn for mn, m in ps["mutations"].items() if not m["all_required_detected"]]
            need = [f"{x.id}/{o}" for x in _SC.EXTRA_P for o in ("A", "B", "race")]
            comp = (prof.complete and ps["reps_per_order"] >= 200 and ps["race_reps"] >= 10000 and all(k in cells for k in need)
                    and set(ps["mutations"]) == set(_SC.MUT_P))
            crit[label] = _grade(f, i, comp, True, f"celdas={ {k: (v['PASS'], v['n']) for k, v in cells.items()} }; mutaciones detectadas="
                                 f"{ {mn: m['all_required_detected'] for mn, m in ps['mutations'].items()} }",
                                 invalid=inval and [f"mutacion no detectada: {inval}"])
        # ---- v0.3.8: escenarios concurrentes de las funciones nuevas (V-38)
        vs = S.get("vscen")
        label = "V-38 escenarios concurrentes de v0.3.8 (revocacion, organizacion, ...; ordenes A/B, carrera, mutaciones)"
        if not vs:
            crit[label] = _grade(0, 0, False, False)
        else:
            from . import scenarios as _SC
            sids = [x.id for x in _SC.EXTRA_V]
            cells = {k: v for k, v in vs["cells"].items() if k.split("/")[0] in sids}
            f = [f"{k}: {v['failures']}" for k, v in cells.items() if v["FAIL"]]
            i = [k for k, v in cells.items() if v["INCONCLUSIVE"]]
            inval = [mn for mn, m in vs["mutations"].items() if not m["all_required_detected"]]
            need = [f"{x.id}/{o}" for x in _SC.EXTRA_V for o in (("race",) if x.race_only else ("A", "B", "race"))]
            comp = (prof.complete and vs["reps_per_order"] >= 200 and vs["race_reps"] >= 10000 and all(k in cells for k in need)
                    and set(vs["mutations"]) == set(_SC.MUT_V))
            crit[label] = _grade(f, i, comp, True, f"celdas={ {k: (v['PASS'], v['n']) for k, v in cells.items()} }; mutaciones detectadas="
                                 f"{ {mn: m['all_required_detected'] for mn, m in vs['mutations'].items()} }",
                                 invalid=inval and [f"mutacion no detectada: {inval}"])
        it_ = S.get("integrity")
        label = "V-I reinscripcion, idempotencia, relaciones multi-tenant y TURN_END (casos secuenciales)"
        if not it_:
            crit[label] = _grade(0, 0, False, False)
        else:
            from . import integrity as _IN
            f = [f"{k}: {v['failures']}" for k, v in it_["cells"].items() if v["FAIL"]]
            i = [k for k, v in it_["cells"].items() if v["INCONCLUSIVE"]]
            comp = (prof.complete and it_["reps"] >= 200 and it_["n_cases"] == len(_IN.CASES)
                    and all(f"{c['id']}/-" in it_["cells"] for c in _IN.CASES))
            crit[label] = _grade(f, i, comp, True, f"{it_['n_cases']} casos x {it_['reps']}; "
                                 + ("; ".join(f"{k}: {v['PASS']}/{v['n']}" for k, v in it_["cells"].items() if v["PASS"] != v["n"]) or "todos PASS"))
        tm = S.get("temporal")
        label = "V-T instante efectivo (T-P2-1, T-P2-2, T-P2-3, T-C6-1, T-F1-1, T-INV-1)"
        if not tm:
            crit[label] = _grade(0, 0, False, False)
        else:
            f = [f"{k}: {v['failures']}" for k, v in tm["cells"].items() if v["FAIL"]]
            i = [k for k, v in tm["cells"].items() if v["INCONCLUSIVE"]]
            crit[label] = _grade(f, i, prof.complete and tm["reps"] >= 200 and len(tm["cells"]) == 6, True,
                                 "; ".join(f"{k}: {v['PASS']}/{v['n']}" for k, v in tm["cells"].items()))
        a1 = S.get("a1reg")
        label = "V-A1 aislamiento de la mezcla (regresion int19 -> mix, control negativo, CLI con race reutilizada)"
        if not a1:
            crit[label] = _grade(0, 0, False, False)
        else:
            crit[label] = _grade([k for k, v in a1["checks"].items() if v == "FAIL"], [k for k, v in a1["checks"].items() if v == "INCONCLUSIVE"],
                                 prof.complete and len(a1["checks"]) == 4, True, json.dumps(a1["checks"], ensure_ascii=False))
    # etapas con evidencia de otro commit: sus criterios quedan INCONCLUSOS (nunca aprobados), con el motivo
    for st, why in foreign.items():
        for cid in DEPENDS.get(st, []):
            for k in list(crit):
                if k.split(" ")[0] == cid and crit[k]["status"] != REJ:
                    crit[k] = dict(status=INC, inconclusive=[f"{st}: {why}"], detail=crit[k].get("detail", "") + f" [etapa {st}: {why}]")
                elif k.split(" ")[0] == cid:
                    crit[k]["detail"] = crit[k].get("detail", "") + f" [ademas, etapa {st}: {why}]"
    # v0.3.8 DR7-1: V13-INI y V13-AUDIT al comienzo y al final de cada etapa (__main__._v13_audit)
    dr7 = {k: (v.get("v13_ini"), v.get("v13_end")) for k, v in S.items() if "v13_ini" in v}
    label = "V-V13 auditoria de V13 al comienzo y al final de cada etapa (DR7-1)"
    if not dr7:
        crit[label] = _grade(0, 0, False, False)
    else:
        bad = sorted(k for k, (i, e) in dr7.items() if i or e)
        det = f"{len(dr7)} etapas auditadas; con V13 rota: {bad or 'ninguna'}"
        crit[label] = dict(status=INVALID, invalid=bad, detail=det) if bad else _grade(0, 0, prof.complete, True, det)
        for st in bad:
            for cid in DEPENDS.get(st, []):
                for k in list(crit):
                    if k.split(" ")[0] == cid and crit[k]["status"] != REJ:
                        crit[k] = dict(status=INVALID, invalid=[f"{st}: V13 al comienzo o al final"],
                                       detail=crit[k].get("detail", "") + f" [etapa {st}: DR7-1]")
    statuses = [c["status"] for c in crit.values()]
    if not harness_ran:
        overall = "INCONCLUSA: faltan las pruebas de validez del arnes"
    elif not harness_valid:
        overall = "ARNES INVALIDO: " + ", ".join(k for k, v in validity.items() if v != "OK")
    elif INVALID in statuses:
        overall = "ARNES INVALIDO en: " + "; ".join(k.split(' ')[0] for k, c in crit.items() if c["status"] == INVALID)
    elif REJ in statuses:
        overall = "RECHAZADA en esta instancia local por: " + "; ".join(k.split(' ')[0] for k, c in crit.items() if c["status"] == REJ)
    elif INC in statuses or NOTRUN in statuses:
        overall = "INCONCLUSA (hay criterios inconclusos o no ejecutados)"
    elif SAMPLE in statuses:
        overall = "SIN VEREDICTO: perfil " + prof.name + " (repeticiones insuficientes); no constituye aprobacion"
    else:
        overall = "APROBADA en PostgreSQL LOCAL con esta pasada (requiere las 2 pasadas con semillas distintas; NO valida Supabase)"
    return dict(profile=prof.name, profile_complete=prof.complete, harness_validity=validity, criteria=crit, overall=overall,
                foreign_stages=foreign, tested_commit=(current_harness or {}).get("git_commit"))


def render_md(v, env=None, summaries=None):
    L = [f"# Veredicto PoC-G (perfil `{v['profile']}`, mecanismo `{v.get('lock_mech', 'rows')}`)", "", f"**Global:** {v['overall']}", "",
         "_Instancia PostgreSQL 16.15 local; no es una validacion de Supabase._", ""]
    if summaries:
        L += ["## Procedencia de las etapas", "", "| Etapa | Commit del arnes | Semilla | Conservada de |", "|---|---|---|---|"]
        for k, s in summaries.items():
            ru = s.get("reused_from")
            h = (ru or {}).get("harness") or s.get("harness") or {}
            cm = (h.get("git_commit") or "?")[:10] if isinstance(h, dict) else "?"
            L.append(f"| {k} | {cm}{' (sucio)' if isinstance(h, dict) and h.get('git_dirty') else ''} | "
                     f"{(ru or {}).get('seeds', {}).get('seed') if ru else s.get('seed', '?')} | {ru['dir'] if ru else '— (ejecutada aqui)'} |")
        L.append("")
    if v.get("foreign_stages"):
        L += ["## Etapas que NO cuentan (evidencia de otro commit o arbol sucio)", ""]
        L += [f"- {k}: {why}" for k, why in v["foreign_stages"].items()] + [""]
    if v.get("tested_commit"):
        L += [f"Commit probado: `{v['tested_commit']}`", ""]
    L += ["## Validez del arnes", ""]
    for k, s in v["harness_validity"].items(): L.append(f"- {k}: **{s}**")
    L += ["", "## Criterios (C.9 sin cambios; V-ADV, V-K, V-R, V-P, V-I, V-T y V-A1 adicionales)", "", "| Criterio | Estado | Detalle |", "|---|---|---|"]
    for k, c in v["criteria"].items():
        L.append(f"| {k} | **{c['status']}** | {c.get('detail','')} |")
    return "\n".join(L) + "\n"
