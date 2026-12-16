"""Veredicto por criterio de C.9 a partir de los resumenes de etapa. Nunca declara aprobacion con un perfil incompleto,
con iteraciones inconclusas o con un arnes que no supera sus pruebas de validez."""
import json

OK, REJ, INC, SAMPLE, NOTRUN, INVALID = "APROBADO (local)", "RECHAZADO", "INCONCLUSO", "SIN FALLOS EN LA MUESTRA (no es aprobacion)", "NO EJECUTADO", "ARNES INVALIDO"


def _grade(fails, incons, complete, ran=True, detail=""):
    if not ran: return dict(status=NOTRUN, detail=detail)
    if fails: return dict(status=REJ, fails=fails, detail=detail)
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


def compute(prof, S):
    """S: dict stage -> resumen. Devuelve dict con criterios, validez del arnes y veredicto global."""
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
        crit["Mezcla de operaciones (C.10): 2 ejecuciones"] = _grade([r["run_index"] for r in mf], [r["run_index"] for r in mi],
                                                                    prof.complete and mix["seconds_each"] >= 1800 and len(mix["runs"]) == 2, True,
                                                                    "; ".join(f"run{r['run_index']}: ops={r.get('total_ops')} V={r.get('v_final')} J-expire={r.get('j_expired_turns', 'n/d')} turnos en {r.get('j_expire_runs', 'n/d')} pasadas; diagnostico reserved de anonimizados={r.get('v3_split_final')}" for r in mix["runs"]))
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
    statuses = [c["status"] for c in crit.values()]
    if not harness_ran:
        overall = "INCONCLUSA: faltan las pruebas de validez del arnes"
    elif not harness_valid:
        overall = "ARNES INVALIDO: " + ", ".join(k for k, v in validity.items() if v != "OK")
    elif REJ in statuses:
        overall = "RECHAZADA en esta instancia local por: " + "; ".join(k.split(' ')[0] for k, c in crit.items() if c["status"] == REJ)
    elif INC in statuses or NOTRUN in statuses:
        overall = "INCONCLUSA (hay criterios inconclusos o no ejecutados)"
    elif SAMPLE in statuses:
        overall = "SIN VEREDICTO: perfil " + prof.name + " (repeticiones insuficientes); no constituye aprobacion"
    else:
        overall = "APROBADA en PostgreSQL LOCAL con esta pasada (requiere las 2 pasadas con semillas distintas; NO valida Supabase)"
    return dict(profile=prof.name, profile_complete=prof.complete, harness_validity=validity, criteria=crit, overall=overall)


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
    L += ["## Validez del arnes", ""]
    for k, s in v["harness_validity"].items(): L.append(f"- {k}: **{s}**")
    L += ["", "## Criterios de C.9", "", "| Criterio | Estado | Detalle |", "|---|---|---|"]
    for k, c in v["criteria"].items():
        L.append(f"| {k} | **{c['status']}** | {c.get('detail','')} |")
    return "\n".join(L) + "\n"
