"""Prueba OBLIGATORIA de interbloqueo deliberado (valida que el arnes DETECTA 40P01) y su control sin interbloqueo.

Datos: dos filas de `memberships` (A = S1, B = S2), de una organizacion nueva por iteracion.
Bloqueo usado en todos los pasos: SELECT id FROM memberships WHERE id = <fila> FOR NO KEY UPDATE   (L(R3, X, fila))

INVERTIDO (debe producir 40P01):
  T1: BEGIN; L(R3,X,A)                       -> concedido
  T2: BEGIN; L(R3,X,B)                       -> concedido
  T1: L(R3,X,B)  (asincrono)                 -> espera a T2   [el arnes lo observa: Lock + pg_blocking_pids]
  T2: L(R3,X,A)  (asincrono)                 -> espera a T1: ciclo T1->T2->T1
  El servidor detecta el ciclo tras deadlock_timeout (1 s): UNA sesion recibe SQLSTATE 40P01 (y hace ROLLBACK);
  la otra obtiene su bloqueo, COMMIT, y ambas sesiones quedan utilizables (se comprueba con una transaccion posterior).
CONTROL (orden consistente A -> B en ambas; NO debe producir 40P01):
  T1: BEGIN; L(R3,X,A)                       -> concedido
  T2: BEGIN; L(R3,X,A)  (asincrono)          -> espera a T1 [observado]
  T1: L(R3,X,B); COMMIT                      -> T2 obtiene A, luego L(R3,X,B), COMMIT
Si el arnes no detecta el 40P01 del caso INVERTIDO, o ve uno en el CONTROL, el arnes es invalido."""
import time, traceback
import psycopg
from . import config, fixtures as F
from .harness import PASS, FAIL, INCONCLUSIVE

LOCK_SQL = "SELECT id FROM memberships WHERE id=%s FOR NO KEY UPDATE"
# Con --lock-mech advisory el mismo ciclo se construye con bloqueos de aviso exclusivos (R3, clave de 64 bits), para comprobar
# que el detector de interbloqueos de PostgreSQL tambien los ve (40P01) y que el arnes lo detecta.
LOCK_SQL_ADVISORY = "SELECT pg_advisory_xact_lock(pocg_akey(3, 1, %s::uuid))"


def _begin(c):
    c.execute("BEGIN ISOLATION LEVEL READ COMMITTED")
    c.execute("SELECT set_config('application_name', 'DL:begin', false)")


def _lock(c, m, tag):
    c.execute("SELECT set_config('application_name', %s, false)", (f"DL:{tag}",))
    t = time.monotonic()
    try:
        from . import ops as OPS
        c.execute(LOCK_SQL_ADVISORY if OPS.MECH == "advisory" else LOCK_SQL, (m,)).fetchall()
        return dict(ok=True, sqlstate=None, t=time.monotonic() - t)
    except psycopg.Error as e:
        try: c.execute("ROLLBACK")
        except Exception: pass
        return dict(ok=False, sqlstate=e.sqlstate, err=str(e).splitlines()[0], t=time.monotonic() - t)


def _commit(c):
    c.execute("COMMIT")


def _post_use(c):
    """Comprueba que la sesion puede seguir usandose tras el interbloqueo."""
    c.execute("BEGIN"); n = c.execute("SELECT 1").fetchone()[0]; c.execute("COMMIT")
    return n == 1


def _cycle_observed(rig, fa, fb, tmax=config.T_MAX_HARNESS):
    t0 = time.monotonic()
    while time.monotonic() - t0 < tmax:
        if fa.done() or fb.done():
            return False
        snap = rig.obs.snapshot([rig.s1.pid, rig.s2.pid])
        d = {r["pid"]: r for r in snap}
        a, b = d.get(rig.s1.pid), d.get(rig.s2.pid)
        if a and b and a["wait_event_type"] == "Lock" and b["wait_event_type"] == "Lock" \
                and rig.s2.pid in a["blocking"] and rig.s1.pid in b["blocking"]:
            return dict(snapshot=snap, t_since_start=time.monotonic() - t0)
        time.sleep(config.POLL_INTERVAL)
    return False


def run_once(rig, it, inverted):
    rec = dict(kind="deadlock", scenario="DEADLOCK-" + ("INVERTED" if inverted else "CONTROL"), order="-", iteration=it,
               status=PASS, failures=[], inconclusive=[], sqlstates=[], pids={"T1": rig.s1.pid, "T2": rig.s2.pid})
    f, inc = rec["failures"], rec["inconclusive"]
    s1, s2 = rig.s1, rig.s2
    try:
        with rig.fx.transaction():
            x = F.base(rig.fx)
        A, B = x.S1, x.S2
        s1.submit(_begin).result(30); s2.submit(_begin).result(30)
        r = s1.submit(_lock, A, "T1.1").result(30)
        if not r["ok"]: inc.append(f"T1 primer bloqueo fallo {r}"); raise RuntimeError
        if inverted:
            r = s2.submit(_lock, B, "T2.1").result(30)
            if not r["ok"]: inc.append(f"T2 primer bloqueo fallo {r}"); raise RuntimeError
            t0 = time.monotonic()
            f1 = s1.submit(_lock, B, "T1.2")
            o1 = rig.obs.wait_blocked(s1.pid, s2.pid, f1, "T1.2", config.T_MAX_HARNESS)
            rec["t1_blocked_observation"] = {k: v for k, v in o1.items() if k not in ("t_observed",)}
            if o1["status"] != "blocked":
                inc.append(f"T1 no se observo bloqueada por T2: {o1['status']}"); raise RuntimeError
            f2 = s2.submit(_lock, A, "T2.2")
            cyc = _cycle_observed(rig, f1, f2)
            rec["cycle_observed"] = bool(cyc)
            if cyc: rec["cycle_snapshot"] = cyc
            r1 = f1.result(60); r2 = f2.result(60)
            rec["t_to_resolution_s"] = time.monotonic() - t0
            rec["T1"], rec["T2"] = r1, r2
            states = [r1["sqlstate"], r2["sqlstate"]]
            rec["sqlstates"] = [s for s in states if s]
            if states.count("40P01") != 1:
                f.append(f"harness_invalid:se esperaba exactamente un 40P01 y se obtuvo {states}")
            survivor, victim = (s2, s1) if r1["sqlstate"] == "40P01" else (s1, s2)
            sr = r2 if r1["sqlstate"] == "40P01" else r1
            if not sr["ok"]:
                f.append(f"survivor_failed:la otra sesion no pudo continuar {sr}")
            else:
                survivor.submit(_commit).result(30)
            if not (s1.submit(_post_use).result(30) and s2.submit(_post_use).result(30)):
                f.append("sessions_unusable:alguna sesion no quedo utilizable tras el interbloqueo")
            rec["victim"] = "T1" if victim is s1 else "T2"
            if not cyc:
                f.append("cycle_not_observed:no se observo el ciclo de espera mutuo antes de la resolucion")
        else:
            f2 = s2.submit(_lock, A, "T2.1")
            o2 = rig.obs.wait_blocked(s2.pid, s1.pid, f2, "T2.1", config.T_MAX_HARNESS)
            rec["t2_blocked_observation"] = {k: v for k, v in o2.items() if k != "t_observed"}
            if o2["status"] != "blocked":
                inc.append(f"T2 no se observo bloqueada por T1: {o2['status']}"); raise RuntimeError
            r = s1.submit(_lock, B, "T1.2").result(30)
            s1.submit(_commit).result(30)
            r2 = f2.result(60)
            r3 = s2.submit(_lock, B, "T2.2").result(30)
            s2.submit(_commit).result(30)
            rec["sqlstates"] = [s for s in (r["sqlstate"], r2["sqlstate"], r3["sqlstate"]) if s]
            if rec["sqlstates"]:
                f.append(f"unexpected_error:el control no debia dar errores: {rec['sqlstates']}")
    except RuntimeError:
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
    rec["status"] = INCONCLUSIVE if inc else (FAIL if f else PASS)
    return rec
