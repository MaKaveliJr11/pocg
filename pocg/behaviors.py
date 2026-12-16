"""Confirmaciones de C.1 (filas marcadas 'verificar') en la version de PostgreSQL de prueba."""
import time, traceback
import psycopg
from . import config, fixtures as F
from .harness import PASS, FAIL, INCONCLUSIVE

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
    return out
