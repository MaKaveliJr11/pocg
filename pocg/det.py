"""Escenarios deterministas (orden A / B con barreras por observacion de bloqueos) y carrera libre."""
import random, threading, time, traceback
from concurrent.futures import TimeoutError as FutTimeout
import psycopg
from . import config, verify
from .harness import PASS, FAIL, INCONCLUSIVE
from .ops import E8a, TurnTerminator
from . import ops as OPS
from . import fixtures as F


def _check_common(rig, x, scn, order, o1, o2, rec, failures, member):
    """V1-V4,V6 (acotadas a la organizacion), V5 y comprobaciones posteriores especificas del escenario."""
    v = verify.run_v(rig.fx, org=x.org)
    rec["v"] = verify.v_summary(v)
    if not verify.v_clean(v):
        rec["v_violation"] = True
        failures.append("invariant:V1-V6 " + str(rec["v"]))
    e = verify.check_v5(o1.result, rig.fx, member)
    # v0.3.8 4d: en CON-38p/q orden B, T2 retira DESPUES y legitimamente la relacion que motivo el aplazamiento (UNENROLL o
    # ARCHIVE). V5 comprueba la relacion al final, asi que en esas celdas se omite SOLO ese mensaje; el post del escenario
    # comprueba lo demas (S1 sin anonimizar, inscripcion retirada o clase archivada, turno intacto).
    if scn is not None and order in getattr(scn, "v5_relation_removed_after", ()):
        e = [m for m in e if "pero la relacion no existe" not in m]
    for m in e:
        failures.append("invariant:" + m)
        rec["v_violation"] = True
    if scn is not None:
        for m in scn.post(rig.fx, x, order, o1, o2):
            failures.append("post:" + m)


def _sql_failures(outs, failures, rec):
    for o in outs:
        if o["sqlstate"]:
            rec["sqlstates"].append(o["sqlstate"])
            failures.append(f"sqlstate:{o['sqlstate']} en {o['op']} ({o['error']})")


def run_det_iteration(rig, scn, order, it, mut=None, t_max=config.T_MAX_HARNESS, rec_extra=None):
    """Una iteracion determinista. Devuelve el registro (dict) con status PASS/FAIL/INCONCLUSIVE."""
    rec = dict(kind="det", scenario=scn.id, order=order, iteration=it, mutation=(mut or {}).get("name"),
               status=PASS, failures=[], inconclusive=[], sqlstates=[], pids={})
    if rec_extra: rec.update(rec_extra)
    failures, inc = rec["failures"], rec["inconclusive"]
    try:
        with rig.fx.transaction():
            x = scn.setup(rig.fx)
        o1, o2 = scn.ops(x, mut)
        s1, s2 = rig.s1, rig.s2
        rec["pids"] = {"T1": s1.pid, "T2": s2.pid}
        who_wait, step = scn.block[order]
        if OPS.MECH == "gate":
            step = "R0"      # con la compuerta, todo par E8a/T2 de C.6 entra en conflicto en R0 (ver docs/MECANISMOS.md)
        if order == "A":
            hold = (s2, o2, "T2"); wait = (s1, o1, "T1")
        else:
            hold = (s1, o1, "T1"); wait = (s2, o2, "T2")
        assert wait[2] == who_wait, "tabla de bloqueos inconsistente"
        t0 = time.monotonic()
        hr = hold[0].submit(hold[1].run_hold).result(timeout=config.OP_TIMEOUT)
        if hr["state"] != "held" or hr["sqlstate"]:
            inc.append(f"el retenedor {hold[2]} no alcanzo el punto de retencion: {hr}")
            raise _Abort()
        fw = wait[0].submit(wait[1].run_all)
        obs = rig.obs.wait_blocked(wait[0].pid, hold[0].pid, fw, step, t_max)
        rec["expected_lock"] = f"{wait[2]} espera en {step} bloqueada por {hold[2]}"
        rec["lock_observed"] = obs["status"] == "blocked"
        rec["observed"] = {k: v for k, v in obs.items() if k != "t_observed"}
        if obs["status"] != "blocked":
            failures.append(f"expected_lock_absent:{obs['status']} (esperado {rec['expected_lock']}; "
                            f"visto paso={obs.get('step')})")
        rh = hold[0].submit(hold[1].run_rest).result(timeout=config.OP_TIMEOUT)
        rw = fw.result(timeout=config.OP_TIMEOUT)
        outs = {hold[2]: rh, wait[2]: rw}
        r1, r2 = outs["T1"], outs["T2"]
        rec["outcomes"] = {"T1": r1, "T2": r2}
        rec["results_pair"] = [r1["result"], r2["result"]]
        rec["monotonic"] = {"t_begin": t0, "t_wait_blocked_observed": obs.get("t_observed"),
                            "T1": [r1["t_start"], r1["t_end"]], "T2": [r2["t_start"], r2["t_end"]]}
        if obs.get("t_observed") and rw["t_end"]:
            rec["wait_s"] = rw["t_end"] - obs["t_observed"] if obs["status"] == "blocked" else None
        _sql_failures([r1, r2], failures, rec)
        exp = scn.expect[order]
        if (r1["result"], r2["result"]) != exp:
            failures.append(f"result_mismatch:obtenido {(r1['result'], r2['result'])} esperado {exp}")
        # orden de commit (pg_xact_commit_timestamp)
        c1, c2 = r1["commit_ts"], r2["commit_ts"]
        rec["commit_ts"] = {"T1": c1, "T2": c2}
        if c1 is None or c2 is None:
            if not (r1["sqlstate"] or r2["sqlstate"]):
                inc.append("sin marca de commit (track_commit_timestamp?)")
        else:
            first_ok = (c2 < c1) if order == "A" else (c1 < c2)
            if not first_ok:
                failures.append(f"commit_order:orden de commit no coincide con el orden {order} (T1={c1}, T2={c2})")
        # V1-V6 + V5 + post
        _check_common(rig, x, scn, order, _view(o1, r1), _view(o2, r2), rec, failures, scn.member(x))
    except _Abort:
        pass
    except (FutTimeout, psycopg.OperationalError, psycopg.InterfaceError, AssertionError, Exception) as e:
        if not isinstance(e, _Abort):
            inc.append(f"error del arnes: {type(e).__name__}: {e}")
            rec["traceback"] = traceback.format_exc()[-1500:]
    finally:
        try:
            rig.reset()
        except Exception as e:
            inc.append(f"reset fallido: {e}")
        if inc:
            try: rig.recover()
            except Exception: pass
    rec["status"] = INCONCLUSIVE if inc else (FAIL if failures else PASS)
    return rec


class _Abort(Exception):
    pass


def _view(op, outcome):
    """Objeto con .result/.xid para las comprobaciones posteriores."""
    class V: pass
    v = V(); v.result = outcome["result"]; v.xid = outcome["xid"]
    for k in ("reason", "membership_status", "enrollment_status", "membership_change"):    # v0.3.8 etapa 4b (H-1)
        setattr(v, k, outcome.get(k))
    return v


# ---------------------------------------------------------------- variante CON-38v (suplementaria)
def run_38v(rig, variant, it, t_max=config.T_MAX_HARNESS):
    """Un turno ya reservado termina durante E8a SIN bloqueos R1-R7.
    'pre': el turno termina (commit) mientras E8a retiene (antes de su evaluacion) -> E8a ve terminal -> ANONYMIZED.
    'post': E8a evalua y confirma antes de que termine el turno -> DEFERRED(in_flight_turn).
    En ambas el terminador NO debe observarse bloqueado (no toma R1-R7) y nunca hay anonimizacion con turno reservado vigente."""
    from .scenarios import BY_ID
    rec = dict(kind="det38v", scenario="CON-38v", order=variant, iteration=it, status=PASS, failures=[], inconclusive=[],
               sqlstates=[], pids={})
    failures, inc = rec["failures"], rec["inconclusive"]
    if OPS.MECH == "gate" and variant == "pre":
        rec["status"] = "NOT_APPLICABLE"
        rec["note"] = "con la compuerta TURN_END toma R0 compartido y debe esperar a E8a: la variante 'pre' no existe por construccion"
        return rec
    try:
        with rig.fx.transaction():
            x = BY_ID["CON-38"].setup(rig.fx)
            x.turn = F.add_turn(rig.fx, x.conv, "reserved")
        o1 = E8a(member=x.S1)
        o2 = TurnTerminator(conversation=x.conv, turn=x.turn)
        s1, s2 = rig.s1, rig.s2
        hr = s1.submit(o1.run_hold).result(timeout=config.OP_TIMEOUT)
        if hr["state"] != "held" or hr["sqlstate"]:
            inc.append("E8a no alcanzo la retencion"); raise _Abort()
        if variant == "pre":
            r2 = s2.submit(o2.run_all).result(timeout=config.OP_TIMEOUT)   # no debe bloquear
            r1 = s1.submit(o1.run_rest).result(timeout=config.OP_TIMEOUT)
            exp = ("ANONYMIZED", "OK")
        else:
            r1 = s1.submit(o1.run_rest).result(timeout=config.OP_TIMEOUT)
            r2 = s2.submit(o2.run_all).result(timeout=config.OP_TIMEOUT)
            exp = ("DEFERRED(in_flight_turn)", "OK")
        rec["results_pair"] = [r1["result"], r2["result"]]
        _sql_failures([r1, r2], failures, rec)
        if (r1["result"], r2["result"]) != exp:
            failures.append(f"result_mismatch:obtenido {tuple(rec['results_pair'])} esperado {exp}")
        _check_common(rig, x, None, variant, _view(o1, r1), _view(o2, r2), rec, failures, x.S1)
    except _Abort:
        pass
    except Exception as e:
        inc.append(f"error del arnes: {type(e).__name__}: {e}")
        rec["traceback"] = traceback.format_exc()[-1500:]
    finally:
        try: rig.reset()
        except Exception as e: inc.append(f"reset fallido: {e}")
        if inc:
            try: rig.recover()
            except Exception: pass
    rec["status"] = INCONCLUSIVE if inc else (FAIL if failures else PASS)
    return rec


# ---------------------------------------------------------------- carrera libre
def run_race_iteration(rig, scn, it, seed):
    """T1 y T2 arrancan a la vez con un retraso aleatorio de 0 a 5 ms (semilla registrada). El resultado debe coincidir
    con alguno de los dos ordenes y cumplir las invariantes."""
    rng = random.Random(f"{seed}:{scn.id}:{it}")
    d1, d2 = rng.uniform(0, 0.005), rng.uniform(0, 0.005)
    rec = dict(kind="race", scenario=scn.id, order="race", iteration=it, seed=seed, delays_s=[d1, d2],
               status=PASS, failures=[], inconclusive=[], sqlstates=[], pids={})
    failures, inc = rec["failures"], rec["inconclusive"]
    try:
        with rig.fx.transaction():
            x = scn.setup(rig.fx)
        o1, o2 = scn.ops(x)
        label = False
        o1.label_steps = o2.label_steps = False        # sin set_config extra: menos perturbacion en la carrera
        rec["pids"] = {"T1": rig.s1.pid, "T2": rig.s2.pid}
        bar = threading.Barrier(2)

        def task(op, d):
            def f(conn):
                bar.wait(timeout=30)
                time.sleep(d)                            # retraso aleatorio 0-5 ms: parte del diseno de la carrera
                return op.run_all(conn)
            return f
        f1 = rig.s1.ex.submit(task(o1, d1), rig.s1.conn)
        f2 = rig.s2.ex.submit(task(o2, d2), rig.s2.conn)
        r1 = f1.result(timeout=config.OP_TIMEOUT); r2 = f2.result(timeout=config.OP_TIMEOUT)
        rec["results_pair"] = [r1["result"], r2["result"]]
        rec["commit_ts"] = {"T1": r1["commit_ts"], "T2": r2["commit_ts"]}
        rec["monotonic"] = {"T1": [r1["t_start"], r1["t_end"]], "T2": [r2["t_start"], r2["t_end"]]}
        _sql_failures([r1, r2], failures, rec)
        pair = (r1["result"], r2["result"])
        c1, c2 = r1["commit_ts"], r2["commit_ts"]
        ambiguous = scn.expect["A"] == scn.expect["B"]
        if ambiguous:
            # los dos ordenes dan el mismo par (solo escenarios de colision): el orden se deduce del commit, no del resultado
            order = (("A" if c2 < c1 else "B") if (c1 is not None and c2 is not None) else None) if pair == scn.expect["A"] else None
            rec["order_inferred_from"] = "commit_ts"
        else:
            order = next((o for o in ("A", "B") if scn.expect[o] == pair), None)
        rec["inferred_order"] = order
        if order is None:
            failures.append(f"result_mismatch:{pair} no coincide con ningun orden ({scn.expect})")
        if order and not ambiguous and c1 is not None and c2 is not None:
            if not ((c2 < c1) if order == "A" else (c1 < c2)):
                failures.append(f"commit_order:orden de commit incoherente con el resultado ({order})")
        _check_common(rig, x, scn if order else None, order or "A", _view(o1, r1), _view(o2, r2), rec, failures, scn.member(x))
    except Exception as e:
        inc.append(f"error del arnes: {type(e).__name__}: {e}")
        rec["traceback"] = traceback.format_exc()[-1500:]
    finally:
        try: rig.reset()
        except Exception as e: inc.append(f"reset fallido: {e}")
        if inc:
            try: rig.recover()
            except Exception: pass
    rec["status"] = INCONCLUSIVE if inc else (FAIL if failures else PASS)
    return rec
