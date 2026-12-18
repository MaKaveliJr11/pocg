"""v0.3.6 T-1..T-3: instante efectivo (docs/DECISIONES_v036.md §3). Pruebas deterministas con espera de bloqueo OBSERVADA
(barrera + pg_blocking_pids, no pausas para ordenar). La unica espera de reloj es deliberada y es el objeto de la prueba:
dejar que un turno o un codigo VENZA mientras la operacion esta bloqueada.

T-P2-1  turno que vence durante la espera de E8a            -> ANONYMIZED; anonymized_at = t > expires_at y t >= commit del retenedor
T-P2-2  turno vigente al comprobar                          -> DEFERRED(in_flight_turn); anonymized_at nulo
T-P2-3  frontera: expires_at = t exacto (no vigente)        -> ANONYMIZED, V3 limpio; t+1us -> DEFERRED; t-1us -> ANONYMIZED
        (instante fijado con pocg.fixed_clock SOLO en la sesion de esta prueba)
T-C6-1  codigo que vence durante la espera de C6            -> CODE_INVALID, sin inscripcion; t > expires_at
T-INV-1 invitacion que vence durante la espera de B7     -> INVITATION_INVALID (expired), perfil provisioned; t > expires_at (v0.3.8 4b)
T-F1-1  F1 espera antes de crear el turno                   -> expires_at - 10 min = t >= commit del retenedor; la espera no consume vigencia
Cada iteracion registra los instantes relevantes (BEGIN, vencimiento, commit del retenedor, instante efectivo)."""
import time, traceback, datetime
from . import config, db, fixtures as F, verify
from .ops import E8a, C6, C8, F1, B7, ReadPoll
from .harness import PASS, FAIL, INCONCLUSIVE

EXPIRE_IN_S = 0.5          # el turno/codigo vence 0,5 s despues de crearse (la operacion ya esta esperando)
MARGIN_S = 0.1             # se libera el bloqueo 0,1 s despues del vencimiento (reloj del servidor)


def _ts(epoch):
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc) if epoch is not None else None


def _wait_server_past(fx, t, margin=MARGIN_S):
    while fx.execute("SELECT clock_timestamp() > %s + make_interval(secs => %s)", (t, margin)).fetchone()[0] is False:
        time.sleep(0.01)


def _rec(name, it):
    return dict(kind="temporal", scenario=name, order="-", iteration=it, status=PASS, failures=[], inconclusive=[], sqlstates=[])


def _finish(rig, rec):
    try:
        rig.reset()
    except Exception as e:
        rec["inconclusive"].append(f"reset fallido: {e}")
    if rec["inconclusive"]:
        try: rig.recover()
        except Exception: pass
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    return rec


def _blocked_e8a(rig, rec, expires_sql, release_after_expiry):
    """Fixture S1 sin P1 + conversacion con turno reserved (expires_sql); F7 retiene R3 C de S1; E8a (R3 X) espera."""
    with rig.fx.transaction():
        x = F.base(rig.fx); cv = F.add_conversation(rig.fx, x, x.S1)
        t = F.add_turn(rig.fx, cv, "reserved", expires_sql)
    exp = rig.fx.execute("SELECT expires_at FROM help_turns WHERE id=%s", (t,)).fetchone()[0]
    holder = ReadPoll(student=x.S1, klass=x.K1)
    h = rig.s2.submit(holder.run_hold).result(config.OP_TIMEOUT)
    if h["state"] != "held":
        rec["inconclusive"].append(f"retenedor no alcanzo el punto de retencion: {h}"); return None
    op = E8a(member=x.S1)
    f = rig.s1.submit(op.run_all)
    obs = rig.obs.wait_blocked(rig.s1.pid, rig.s2.pid, f, "R3", config.T_MAX_HARNESS)
    rec["lock_observed"] = obs["status"] == "blocked"
    if obs["status"] != "blocked":
        rec["failures"].append(f"expected_lock_absent:{obs['status']} (E8a debia esperar en R3)")
    if release_after_expiry:
        _wait_server_past(rig.fx, exp)
    hr = rig.s2.submit(holder.run_rest).result(config.OP_TIMEOUT)
    r = f.result(config.OP_TIMEOUT)
    row = rig.fx.execute("SELECT anonymized_at FROM memberships WHERE id=%s", (x.S1,)).fetchone()
    v = verify.run_v(rig.fx, org=x.org)
    rec.update(expires_at=exp.isoformat(), holder_commit=_ts(hr["commit_ts"]).isoformat() if hr["commit_ts"] else None,
               e8a_result=r["result"], e8a_sqlstate=r["sqlstate"], t_effective=r["t_effective"],
               anonymized_at=row[0].isoformat() if row[0] else None, v=verify.v_summary(v))
    if r["sqlstate"]: rec["failures"].append(f"sqlstate:{r['sqlstate']} {r['error']}")
    if not verify.v_clean(v): rec["failures"].append(f"invariant:{verify.v_summary(v)}")
    return dict(x=x, exp=exp, hr=hr, r=r, anon=row[0])


def t_p2_1(rig, it):
    rec = _rec("T-P2-1 turno vence durante la espera", it)
    try:
        d = _blocked_e8a(rig, rec, f"clock_timestamp() + interval '{EXPIRE_IN_S} seconds'", True)
        if d:
            if d["r"]["result"] != "ANONYMIZED":
                rec["failures"].append(f"result_mismatch:{d['r']['result']} (esperado ANONYMIZED: el turno ya habia vencido al comprobar)")
            elif d["anon"] is None or not d["anon"] > d["exp"]:
                rec["failures"].append("temporal:anonymized_at no es posterior al vencimiento")
            hc = _ts(d["hr"]["commit_ts"])
            if d["anon"] is not None and hc is not None and d["anon"] < hc:
                rec["failures"].append("temporal:el instante efectivo es anterior al commit del retenedor (tomado antes de obtener el bloqueo)")
            if d["r"]["t_effective"] and d["anon"] and datetime.datetime.fromisoformat(d["r"]["t_effective"]) != d["anon"]:
                rec["failures"].append("temporal:el instante de P2 no coincide con anonymized_at")
    except Exception as e:
        rec["inconclusive"].append(f"error del arnes: {type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-1200:]
    return _finish(rig, rec)


def t_p2_2(rig, it):
    rec = _rec("T-P2-2 turno vigente al comprobar", it)
    try:
        d = _blocked_e8a(rig, rec, "clock_timestamp() + interval '10 minutes'", False)
        if d:
            if d["r"]["result"] != "DEFERRED(in_flight_turn)":
                rec["failures"].append(f"result_mismatch:{d['r']['result']} (esperado DEFERRED(in_flight_turn))")
            if d["anon"] is not None:
                rec["failures"].append("temporal:anonimizado con un turno vigente")
    except Exception as e:
        rec["inconclusive"].append(f"error del arnes: {type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-1200:]
    return _finish(rig, rec)


def t_p2_3(rig, it):
    """Frontera exacta con instante fijo (pocg.fixed_clock solo en la sesion de E8a, solo aqui). Tres variantes por iteracion."""
    rec = _rec("T-P2-3 frontera expires_at = t", it)
    try:
        T = rig.fx.execute("SELECT date_trunc('second', clock_timestamp()) + interval '1 hour'").fetchone()[0]
        out = {}
        for tag, delta, want in (("igual", "0", "ANONYMIZED"), ("mas_1us", "1 microsecond", "DEFERRED(in_flight_turn)"),
                                 ("menos_1us", "-1 microsecond", "ANONYMIZED")):
            with rig.fx.transaction():
                x = F.base(rig.fx); cv = F.add_conversation(rig.fx, x, x.S1)
                rig.fx.execute("INSERT INTO help_turns (id, conversation_id, status, expires_at) VALUES (%s,%s,'reserved', %s::timestamptz + %s::interval)",
                               (F.U(), cv, T, delta))
            rig.s1.submit(lambda c: c.execute("SELECT set_config('pocg.fixed_clock', %s, false)", (T.isoformat(),))).result(30)
            try:
                r = rig.s1.submit(E8a(member=x.S1).run_all).result(config.OP_TIMEOUT)
            finally:
                rig.s1.submit(lambda c: c.execute("SELECT set_config('pocg.fixed_clock', '', false)")).result(30)
            anon = rig.fx.execute("SELECT anonymized_at FROM memberships WHERE id=%s", (x.S1,)).fetchone()[0]
            v = verify.run_v(rig.fx, org=x.org)
            out[tag] = dict(result=r["result"], sqlstate=r["sqlstate"], anonymized_at=anon.isoformat() if anon else None,
                            fixed_t=T.isoformat(), v=verify.v_summary(v))
            if r["result"] != want: rec["failures"].append(f"result_mismatch:{tag} {r['result']} (esperado {want})")
            if want == "ANONYMIZED" and anon != T: rec["failures"].append(f"temporal:{tag} anonymized_at {anon} != t {T}")
            if not verify.v_clean(v): rec["failures"].append(f"invariant:{tag} {verify.v_summary(v)}")
        rec["variants"] = out
        rec["semantics"] = "vigente sii expires_at > t (estricto); V3 usa la misma comparacion con anonymized_at = t"
        # control: sin instante fijo la sesion vuelve a clock_timestamp()
        drift = rig.s1.submit(lambda c: c.execute("SELECT abs(extract(epoch FROM pocg_clock() - clock_timestamp()))").fetchone()[0]).result(30)
        rec["clock_restored_drift_s"] = float(drift)
        if drift > 1: rec["failures"].append("temporal:pocg_clock no volvio a clock_timestamp() tras la prueba")
    except Exception as e:
        rec["inconclusive"].append(f"error del arnes: {type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-1200:]
    return _finish(rig, rec)


def t_c6_1(rig, it):
    rec = _rec("T-C6-1 codigo vence durante la espera", it)
    try:
        with rig.fx.transaction():
            x = F.base(rig.fx); code = F.U()
            rig.fx.execute("INSERT INTO class_join_codes (id, class_id, status, expires_at) VALUES (%s,%s,'active', clock_timestamp() + %s::interval)",
                           (code, x.K1, f"{EXPIRE_IN_S} seconds"))
        exp = rig.fx.execute("SELECT expires_at FROM class_join_codes WHERE id=%s", (code,)).fetchone()[0]
        holder = ReadPoll(student=x.S1, klass=x.K1)
        h = rig.s2.submit(holder.run_hold).result(config.OP_TIMEOUT)
        if h["state"] != "held": raise RuntimeError(f"retenedor: {h}")
        op = C6(student=x.S1, klass=x.K1, code=code)
        f = rig.s1.submit(op.run_all)
        obs = rig.obs.wait_blocked(rig.s1.pid, rig.s2.pid, f, "R3", config.T_MAX_HARNESS)
        rec["lock_observed"] = obs["status"] == "blocked"
        if obs["status"] != "blocked": rec["failures"].append(f"expected_lock_absent:{obs['status']}")
        _wait_server_past(rig.fx, exp)
        hr = rig.s2.submit(holder.run_rest).result(config.OP_TIMEOUT)
        r = f.result(config.OP_TIMEOUT)
        n = rig.fx.execute("SELECT count(*) FROM class_enrollments WHERE student_membership_id=%s AND class_id=%s", (x.S1, x.K1)).fetchone()[0]
        rec.update(expires_at=exp.isoformat(), holder_commit=_ts(hr["commit_ts"]).isoformat() if hr["commit_ts"] else None,
                   c6_result=r["result"], t_effective=r["t_effective"], enrollments=n)
        if r["sqlstate"]: rec["failures"].append(f"sqlstate:{r['sqlstate']} {r['error']}")
        if r["result"] != "CODE_INVALID": rec["failures"].append(f"result_mismatch:{r['result']} (esperado CODE_INVALID)")
        if n: rec["failures"].append("temporal:inscripcion creada con un codigo caducado")
        te = datetime.datetime.fromisoformat(r["t_effective"]) if r["t_effective"] else None
        if te is None or not te > exp: rec["failures"].append("temporal:el instante de la comprobacion no es posterior al vencimiento")
    except Exception as e:
        rec["inconclusive"].append(f"error del arnes: {type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-1200:]
    return _finish(rig, rec)


def t_f1_1(rig, it, hold_s=0.8):
    rec = _rec("T-F1-1 la espera de F1 no consume vigencia", it)
    try:
        with rig.fx.transaction():
            x = F.base(rig.fx)
            E = F.add_enrollment(rig.fx, x, x.S1, x.K1, "active")
            Ep = F.add_enrollment(rig.fx, x, x.S1, x.K3, "pending")
        holder = C8(student=x.S1, klass=x.K3, enrollment=Ep)          # R3 X sobre S1: F1 (R3 C) espera
        h = rig.s2.submit(holder.run_hold).result(config.OP_TIMEOUT)
        if h["state"] != "held": raise RuntimeError(f"retenedor: {h}")
        t_submit = rig.fx.execute("SELECT clock_timestamp()").fetchone()[0]
        op = F1(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=E)
        f = rig.s1.submit(op.run_all)
        obs = rig.obs.wait_blocked(rig.s1.pid, rig.s2.pid, f, "R3", config.T_MAX_HARNESS)
        rec["lock_observed"] = obs["status"] == "blocked"
        if obs["status"] != "blocked": rec["failures"].append(f"expected_lock_absent:{obs['status']}")
        _wait_server_past(rig.fx, t_submit, hold_s)
        hr = rig.s2.submit(holder.run_rest).result(config.OP_TIMEOUT)
        r = f.result(config.OP_TIMEOUT)
        exp = rig.fx.execute("SELECT h.expires_at FROM help_turns h JOIN conversations v ON v.id=h.conversation_id "
                             "WHERE v.student_membership_id=%s", (x.S1,)).fetchone()
        hc = _ts(hr["commit_ts"])
        rec.update(t_submit=t_submit.isoformat(), holder_commit=hc.isoformat() if hc else None, f1_result=r["result"],
                   t_effective=r["t_effective"], expires_at=exp[0].isoformat() if exp else None)
        if r["sqlstate"] or r["result"] != "OK":
            rec["failures"].append(f"result_mismatch:{r['result']}/{r['sqlstate']} (esperado OK)")
        elif exp:
            start_eff = exp[0] - datetime.timedelta(minutes=10)
            rec["wait_before_turn_s"] = (start_eff - t_submit).total_seconds()
            if hc is not None and start_eff < hc:
                rec["failures"].append("temporal:la vigencia empieza antes del commit del retenedor (instante anterior al bloqueo)")
            if (start_eff - t_submit).total_seconds() < hold_s - 0.05:
                rec["failures"].append("temporal:la espera consumio parte de los 10 minutos")
    except Exception as e:
        rec["inconclusive"].append(f"error del arnes: {type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-1200:]
    return _finish(rig, rec)


def t_inv_1(rig, it):
    """v0.3.8 etapa 4b (pendiente de 4a, DA-2): la invitacion de activacion vence mientras B7 espera en R3."""
    rec = _rec("T-INV-1 invitacion vence durante la espera", it)
    try:
        with rig.fx.transaction():
            x = F.base(rig.fx); F.make_pending_activation(rig.fx, x)
            F.add_invitation(rig.fx, x, expires=f"clock_timestamp() + interval '{EXPIRE_IN_S} seconds'")
        exp = rig.fx.execute("SELECT expires_at FROM invitations WHERE id=%s", (x.inv,)).fetchone()[0]
        holder = ReadPoll(student=x.S1, klass=x.K1)                     # R3 C sobre S1: B7 (R3 X) espera
        h = rig.s2.submit(holder.run_hold).result(config.OP_TIMEOUT)
        if h["state"] != "held": raise RuntimeError(f"retenedor: {h}")
        op = B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv)
        f = rig.s1.submit(op.run_all)
        obs = rig.obs.wait_blocked(rig.s1.pid, rig.s2.pid, f, "R3", config.T_MAX_HARNESS)
        rec["lock_observed"] = obs["status"] == "blocked"
        if obs["status"] != "blocked": rec["failures"].append(f"expected_lock_absent:{obs['status']}")
        _wait_server_past(rig.fx, exp)
        hr = rig.s2.submit(holder.run_rest).result(config.OP_TIMEOUT)
        r = f.result(config.OP_TIMEOUT)
        pf = rig.fx.execute("SELECT account_status FROM profiles WHERE id=%s", (x.prof_S1,)).fetchone()[0]
        st = rig.fx.execute("SELECT status FROM invitations WHERE id=%s", (x.inv,)).fetchone()[0]
        rec.update(expires_at=exp.isoformat(), holder_commit=_ts(hr["commit_ts"]).isoformat() if hr["commit_ts"] else None,
                   b7_result=r["result"], reason=r.get("reason"), t_effective=r["t_effective"], profile=pf, invitation=st)
        if r["sqlstate"]: rec["failures"].append(f"sqlstate:{r['sqlstate']} {r['error']}")
        if (r["result"], r.get("reason")) != ("INVITATION_INVALID", "expired"):
            rec["failures"].append(f"result_mismatch:{r['result']}/{r.get('reason')} (esperado INVITATION_INVALID/expired)")
        if (pf, st) != ("provisioned", "pending"): rec["failures"].append(f"temporal:escrituras con invitacion vencida {(pf, st)}")
        te = datetime.datetime.fromisoformat(r["t_effective"]) if r["t_effective"] else None
        if te is None or not te > exp: rec["failures"].append("temporal:el instante de la comprobacion no es posterior al vencimiento")
    except Exception as e:
        rec["inconclusive"].append(f"error del arnes: {type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-1200:]
    return _finish(rig, rec)


TESTS = [t_p2_1, t_p2_2, t_p2_3, t_c6_1, t_f1_1, t_inv_1]
