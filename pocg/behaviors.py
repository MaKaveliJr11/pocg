"""Confirmaciones de C.1 (filas marcadas 'verificar') en la version de PostgreSQL de prueba."""
import time, traceback
import psycopg
from . import config, fixtures as F
from .harness import PASS, FAIL, INCONCLUSIVE
from .ops import j_expire_batch, j_expire_all, TurnTerminator

M = {"KEY SHARE": "FOR KEY SHARE", "SHARE": "FOR SHARE", "NO KEY UPDATE": "FOR NO KEY UPDATE", "UPDATE": "FOR UPDATE"}


def _begin(c): c.execute("BEGIN ISOLATION LEVEL READ COMMITTED")
def _rollback(c): c.execute("ROLLBACK")
def _lock(c, mode, row):
    try:
        c.execute(f"SELECT id FROM memberships WHERE id=%s {M[mode]}", (row,)).fetchall()
        return "ok"
    except psycopg.Error as e:
        c.execute("ROLLBACK")
        return e.sqlstate


def _try(rig, holder_fn, req_mode, row, expect_block):
    """T2 pide `req_mode` sobre `row`: devuelve True si el comportamiento coincide con expect_block."""
    f = rig.s2.submit(lambda c: (_begin(c), _lock(c, req_mode, row))[1])
    obs = rig.obs.wait_blocked(rig.s2.pid, rig.s1.pid, f, None, 2.0 if not expect_block else config.T_MAX_HARNESS)
    blocked = obs["status"] == "blocked"
    return blocked, obs, f


def run_all(rig, run):
    out = []
    # --- compatibilidad de modos de bloqueo de fila
    matrix = [("SHARE", "KEY SHARE", False), ("SHARE", "SHARE", False), ("SHARE", "NO KEY UPDATE", True),
              ("NO KEY UPDATE", "KEY SHARE", False), ("NO KEY UPDATE", "SHARE", True), ("NO KEY UPDATE", "NO KEY UPDATE", True),
              ("KEY SHARE", "UPDATE", True)]
    for hold, req, expect_block in matrix:
        rec = dict(kind="behavior", scenario=f"C1.modos[{hold} vs {req}]", status=PASS, failures=[], inconclusive=[], sqlstates=[])
        try:
            with rig.fx.transaction():
                x = F.base(rig.fx)
            rig.s1.submit(_begin).result(30); rig.s1.submit(_lock, hold, x.S1).result(30)
            blocked, obs, f = _try(rig, None, req, x.S1, expect_block)
            rec["blocked"], rec["expected_block"] = blocked, expect_block
            if blocked != expect_block:
                rec["failures"].append(f"behavior:{hold} vs {req}: bloqueo={blocked}, esperado={expect_block}")
            rig.s1.submit(_rollback).result(30)
            f.result(config.OP_TIMEOUT)
            rig.s2.submit(_rollback).result(30)
        except Exception as e:
            rec["inconclusive"].append(f"{type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-800:]
        finally:
            try: rig.reset()
            except Exception: rig.recover()
        rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
        out.append(rec)
    # --- las FK toman FOR KEY SHARE sobre la fila padre (no sustituyen a un bloqueo explicito de estado)
    rec = dict(kind="behavior", scenario="C1.FK-KEY-SHARE", status=PASS, failures=[], inconclusive=[], sqlstates=[])
    try:
        with rig.fx.transaction():
            x = F.base(rig.fx)
        def ins(c):
            _begin(c)
            c.execute("INSERT INTO class_enrollments (id, class_id, student_membership_id, status) VALUES (%s,%s,%s,'active')",
                      (F.U(), x.K1, x.S1))
        rig.s1.submit(ins).result(30)     # T1: hijo insertado, sin commit => KEY SHARE implicito sobre memberships(S1) y classes(K1)
        b_nku, _, f = _try(rig, None, "NO KEY UPDATE", x.S1, False)
        rec["nku_blocked_by_fk"] = b_nku
        if b_nku: rec["failures"].append("behavior:FOR NO KEY UPDATE bloqueado por la FK (no esperado)")
        f.result(config.OP_TIMEOUT); rig.s2.submit(_rollback).result(30)
        b_upd, _, f = _try(rig, None, "UPDATE", x.S1, True)
        rec["update_blocked_by_fk"] = b_upd
        if not b_upd: rec["failures"].append("behavior:FOR UPDATE no se bloqueo: la FK no tomo FOR KEY SHARE")
        rig.s1.submit(_rollback).result(30); f.result(config.OP_TIMEOUT); rig.s2.submit(_rollback).result(30)
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-800:]
    finally:
        try: rig.reset()
        except Exception: rig.recover()
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    out.append(rec)
    # --- READ COMMITTED: lectura posterior al bloqueo ve lo confirmado por quien lo tenia
    rec = dict(kind="behavior", scenario="C1.READ-COMMITTED-relectura", status=PASS, failures=[], inconclusive=[], sqlstates=[])
    try:
        with rig.fx.transaction():
            x = F.base(rig.fx)
        iso = rig.s2.submit(lambda c: (_begin(c), c.execute("SHOW transaction_isolation").fetchone()[0], _rollback(c))[1]).result(30)
        rec["isolation_seen"] = iso
        if iso != "read committed": rec["failures"].append(f"behavior:aislamiento={iso}")
        def holder(c):
            _begin(c); _lock(c, "NO KEY UPDATE", x.S1)
            c.execute("UPDATE memberships SET status='suspended' WHERE id=%s", (x.S1,))
        rig.s1.submit(holder).result(30)
        def waiter(c):
            _begin(c)
            before = c.execute("SELECT status FROM memberships WHERE id=%s", (x.S1,)).fetchone()[0]   # no bloquea: ve 'active'
            _lock(c, "SHARE", x.S1)                                                                     # bloquea hasta el commit de T1
            after = c.execute("SELECT status FROM memberships WHERE id=%s", (x.S1,)).fetchone()[0]    # sentencia nueva
            c.execute("COMMIT")
            return before, after
        f = rig.s2.submit(waiter)
        obs = rig.obs.wait_blocked(rig.s2.pid, rig.s1.pid, f, None, config.T_MAX_HARNESS)
        if obs["status"] != "blocked": rec["failures"].append(f"behavior:no se bloqueo ({obs['status']})")
        rig.s1.submit(lambda c: c.execute("COMMIT")).result(30)
        before, after = f.result(config.OP_TIMEOUT)
        rec["before_after"] = [before, after]
        if (before, after) != ("active", "suspended"):
            rec["failures"].append(f"behavior:relectura posterior al bloqueo ve {after}, esperado suspended (antes {before})")
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-800:]
    finally:
        try: rig.reset()
        except Exception: rig.recover()
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    out.append(rec)
    # --- lock_timeout produce 55P03 (el 40P01 lo confirma la prueba de interbloqueo deliberado)
    rec = dict(kind="behavior", scenario="C1.lock_timeout-55P03", status=PASS, failures=[], inconclusive=[], sqlstates=[])
    try:
        with rig.fx.transaction():
            x = F.base(rig.fx)
        rig.s1.submit(_begin).result(30); rig.s1.submit(_lock, "NO KEY UPDATE", x.S1).result(30)
        def short(c):
            _begin(c); c.execute("SET LOCAL lock_timeout = '300ms'")
            t = time.monotonic(); r = _lock(c, "SHARE", x.S1); return r, time.monotonic() - t
        r, dt = rig.s2.submit(short).result(30)
        rec["sqlstate"], rec["elapsed_s"] = r, dt
        if r != "55P03": rec["failures"].append(f"behavior:lock_timeout dio {r}, esperado 55P03")
        rig.s1.submit(_rollback).result(30)
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-800:]
    finally:
        try: rig.reset()
        except Exception: rig.recover()
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    out.append(rec)
    out += run_j_expire(rig)
    return out


# ------------------------------------------------------------------ J-expire (O-1): contrato del job de caducidad
def _st(c, ids):
    return {str(r[0]): r[1] for r in c.execute("SELECT id, status FROM help_turns WHERE id = ANY(%s::uuid[])", (list(ids),)).fetchall()}


def _jcase(rig, name, fn):
    rec = dict(kind="behavior", scenario=name, status=PASS, failures=[], inconclusive=[], sqlstates=[])
    try:
        fn(rec)
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-800:]
    finally:
        try: rig.reset()
        except Exception: rig.recover()
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    return rec


def run_j_expire(rig):
    out = []
    PAST = "now() - interval '1 minute'"

    def j1(rec):   # idempotencia y alcance: solo reserved vencidos
        with rig.fx.transaction():
            x = F.base(rig.fx); cv = F.add_conversation(rig.fx, x, x.S1)
            exp = [F.add_turn(rig.fx, cv, "reserved", PAST) for _ in range(5)]
            live = [F.add_turn(rig.fx, cv, "reserved") for _ in range(2)]
            com = [F.add_turn(rig.fx, cv, "committed", PAST) for _ in range(2)]
            already = [F.add_turn(rig.fx, cv, "expired", PAST)]
        ours = {str(t) for t in exp + live + com + already}
        first = {str(i) for i in rig.s1.submit(lambda c: j_expire_batch(c)).result(30)} & ours
        second = {str(i) for i in rig.s1.submit(lambda c: j_expire_batch(c)).result(30)} & ours
        st = _st(rig.fx, ours)
        rec.update(first_run=len(first), second_run=len(second), final=st)
        if first != {str(t) for t in exp}: rec["failures"].append(f"behavior:J-expire transiciono {len(first)} (esperado los 5 vencidos)")
        if second: rec["failures"].append(f"behavior:J-expire no es idempotente: segunda ejecucion cambio {len(second)}")
        if any(st[str(t)] != "reserved" for t in live): rec["failures"].append("behavior:J-expire toco turnos vigentes")
        if any(st[str(t)] != "committed" for t in com): rec["failures"].append("behavior:J-expire toco turnos committed")
    out.append(_jcase(rig, "J-1 idempotencia y alcance", j1))

    def j2(rec):   # dos instancias concurrentes: conjuntos disjuntos, nadie espera
        with rig.fx.transaction():
            x = F.base(rig.fx); cv = F.add_conversation(rig.fx, x, x.S1)
            exp = [F.add_turn(rig.fx, cv, "reserved", PAST) for _ in range(6)]
        ours = {str(t) for t in exp}
        a = {str(i) for i in rig.s1.submit(lambda c: j_expire_batch(c, commit=False)).result(30)} & ours   # retiene filas
        t = time.monotonic()
        b = {str(i) for i in rig.s2.submit(lambda c: j_expire_batch(c)).result(10)} & ours
        dt = time.monotonic() - t
        rig.s1.submit(lambda c: c.execute("COMMIT")).result(30)
        c3 = {str(i) for i in rig.s2.submit(lambda c: j_expire_batch(c)).result(30)} & ours
        st = _st(rig.fx, ours)
        rec.update(instance_a=len(a), instance_b=len(b), b_elapsed_s=dt, third=len(c3), final=st)
        if a & b: rec["failures"].append("behavior:dos instancias de J-expire transicionaron el mismo turno")
        if len(a) + len(b) != 6 or c3: rec["failures"].append(f"behavior:transiciones a={len(a)} b={len(b)} tercera={len(c3)} (esperado 6 en total, una vez)")
        if dt > 2.0: rec["failures"].append(f"behavior:la segunda instancia espero {dt:.2f}s (SKIP LOCKED no deberia esperar)")
        if any(v != "expired" for v in st.values()): rec["failures"].append("behavior:quedaron turnos vencidos sin expirar")
    out.append(_jcase(rig, "J-2 instancias concurrentes", j2))

    def j3a(rec):   # J gana: el cierre del turno espera y no transiciona
        with rig.fx.transaction():
            x = F.base(rig.fx); cv = F.add_conversation(rig.fx, x, x.S1); t = F.add_turn(rig.fx, cv, "reserved", PAST)
        rig.s1.submit(lambda c: j_expire_batch(c, commit=False)).result(30)
        tt = TurnTerminator(conversation=cv, turn=t)
        f = rig.s2.submit(tt.run_all)
        obs = rig.obs.wait_blocked(rig.s2.pid, rig.s1.pid, f, "R9", config.T_MAX_HARNESS)
        rig.s1.submit(lambda c: c.execute("COMMIT")).result(30)
        r = f.result(config.OP_TIMEOUT)
        st = _st(rig.fx, [t])[str(t)]
        rec.update(observed=obs["status"], tt_result=r["result"], final=st)
        if obs["status"] != "blocked": rec["failures"].append(f"behavior:TURN_END no espero a J-expire ({obs['status']})")
        if r["result"] != "NOT_RESERVED" or st != "expired": rec["failures"].append(f"behavior:TURN_END={r['result']} estado={st} (esperado NOT_RESERVED/expired)")
    out.append(_jcase(rig, "J-3a J-expire primero vs TURN_END", j3a))

    def j3b(rec):   # el cierre retiene: J lo salta sin esperar; una sola transicion
        with rig.fx.transaction():
            x = F.base(rig.fx); cv = F.add_conversation(rig.fx, x, x.S1); t = F.add_turn(rig.fx, cv, "reserved", PAST)
        tt = TurnTerminator(conversation=cv, turn=t)
        h = rig.s1.submit(tt.run_hold).result(30)
        tm = time.monotonic()
        got = {str(i) for i in rig.s2.submit(lambda c: j_expire_batch(c)).result(10)}
        dt = time.monotonic() - tm
        r = rig.s1.submit(tt.run_rest).result(30)
        again = {str(i) for i in rig.s2.submit(lambda c: j_expire_batch(c)).result(30)}
        st = _st(rig.fx, [t])[str(t)]
        rec.update(hold=h["state"], j_took=str(t) in got, j_elapsed_s=dt, tt_result=r["result"], j_again=str(t) in again, final=st)
        if str(t) in got or str(t) in again: rec["failures"].append("behavior:J-expire transiciono un turno retenido/cerrado")
        if dt > 2.0: rec["failures"].append(f"behavior:J-expire espero {dt:.2f}s")
        if r["result"] != "OK" or st != "committed": rec["failures"].append(f"behavior:TURN_END={r['result']} estado={st} (esperado OK/committed)")
    out.append(_jcase(rig, "J-3b TURN_END primero vs J-expire", j3b))
    return out
