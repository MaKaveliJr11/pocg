"""Cobertura del protocolo de bloqueos de aviso (mecanismo `advisory`) — verificaciones pedidas el 2026-12-16 08:05.

1. SPEC: matriz operacion -> (rango, modo, recurso) transcrita de C.5 (secuencias de bloqueo del plan), NO extraida de ops.py,
   para que la comparacion con lo que el codigo realmente toma no sea tautologica. docs/COBERTURA_ADVISORY.md la explica.
2. Auditoria (pg_locks): cada operacion se ejecuta en una sesion real; en su punto de retencion (todos sus bloqueos tomados) se lee
   pg_locks de esa sesion y se compara con SPEC (recurso a recurso, modo suficiente). Tras COMMIT/ROLLBACK no debe quedar ninguno.
   Prueba negativa: la misma operacion omitiendo CADA rango de SPEC debe ser detectada por la auditoria, y por la guardia de
   escritura (sql/guard_advisory.sql, SQLSTATE PX001) cuando ese rango protege una escritura (GUARD_EXPECTED).
   Exhaustividad: toda subclase de Op de pocg/ops.py debe tener entrada en SPEC; ninguna fuente usa bloqueos de aviso de SESION.
3. Naturaleza transaccional (TX-1..TX-9): liberacion tras COMMIT, ROLLBACK, error, excepcion de una operacion, subtransaccion,
   cancelacion en espera y en ejecucion, terminacion; contraste con bloqueos de sesion.
4. Colisiones (COL-0..COL-4): pares de uuid con la misma clave de 32 bits encontrados por busqueda determinista (semilla);
   demuestran que una colision solo ANADE contencion (nunca quita exclusion), que los espacios de nombres por tabla aislan, que una
   colision dentro de un paso no rompe la exclusion (CON-39-col) y que el orden por clave evita interbloqueos.
Solo aplica al mecanismo `advisory`; con `rows`/`gate` los bloqueos de fila no son visibles en pg_locks (se cubren con mutaciones)."""
import array, hashlib, os, random, re, threading, time, traceback, uuid
import psycopg
from . import config, db, det, fixtures as F, verify, ops as OPS
from .harness import PASS, FAIL, INCONCLUSIVE, ROOT
from .ops import E8a, C1, C3, C4, C6, C7, C8, B3, B7, F1, TurnTerminator, ArchiveClass, Unenroll, ReadPoll, Op
from .scenarios import Scn, p39, BY_ID

# ------------------------------------------------------------------ 1. matriz (de C.5)
# recurso: nombre de un resolutor (abajo). modo: C (compartido) / X (exclusivo).
SPEC = {
    "E8a_student": [("R3", "X", "member"), ("R4", "C", "classes_of_member"), ("R6", "X", "invitations_of_member"),
                    ("R7", "X", "enrollments_of_member")],
    "E8a_teacher": [("R3", "X", "member"), ("R6", "X", "invitations_of_member")],
    "C1": [("R1", "C", "org"), ("R3", "C", "teacher")],
    "C3": [("R3", "C", "teacher"), ("R4", "X", "klass")],
    "C4": [("R3", "C", "new_teacher"), ("R4", "X", "klass")],
    "C6": [("R3", "X", "student"), ("R4", "C", "klass"), ("R6", "X", "code")],
    "C7": [("R3", "C", "student"), ("R4", "C", "klass")],
    "C8": [("R3", "X", "student"), ("R4", "C", "klass"), ("R7", "X", "enrollment")],
    "B3": [("R1", "C", "org"), ("R3", "X", "student"), ("R4", "C", "klass"), ("R6", "X", "invitation")],
    "B7": [("R2", "X", "profile"), ("R3", "X", "student"), ("R4", "C", "klass"), ("R6", "X", "invitation")],
    "F1": [("R1", "C", "org"), ("R3", "C", "student"), ("R4", "C", "klass"), ("R5", "C", "assignment"),
           ("R7", "C", "enrollment"), ("R8", "X", "conversation_of")],
    # auxiliares de la mezcla (no son operaciones del plan, pero crean o cambian P1/P2)
    "ARCHIVE": [("R3", "C", "teacher"), ("R4", "X", "klass")],
    "UNENROLL": [("R3", "C", "student"), ("R4", "C", "klass"), ("R7", "X", "enrollment")],
    "TURN_END": [("R8", "X", "conversation"), ("R9", "X", "turn")],
    "F7": [("R3", "C", "student"), ("R4", "C", "klass")],
}
OP_CLASS = {"E8a_student": E8a, "E8a_teacher": E8a, "C1": C1, "C3": C3, "C4": C4, "C6": C6, "C7": C7, "C8": C8, "B3": B3,
            "B7": B7, "F1": F1, "ARCHIVE": ArchiveClass, "UNENROLL": Unenroll, "TURN_END": TurnTerminator, "F7": ReadPoll}
EXPECTED_RESULT = {"E8a_student": "ANONYMIZED", "E8a_teacher": "ANONYMIZED"}   # resto: OK
# (operacion, rango) cuya omision DEBE detectar la guardia de escritura (el rango protege una escritura de esa operacion).
# El resto de rangos protegen lecturas/orden (p. ej. E8a R4 C frente a C3); su omision la detecta la auditoria.
GUARD_EXPECTED = {
    ("E8a_student", "R3"), ("E8a_student", "R7"), ("E8a_teacher", "R3"),
    ("C1", "R3"), ("C3", "R3"), ("C3", "R4"), ("C4", "R3"), ("C4", "R4"),
    ("C6", "R3"), ("C6", "R4"), ("C6", "R6"), ("C7", "R3"), ("C7", "R4"), ("C8", "R3"), ("C8", "R7"),
    ("B3", "R3"), ("B3", "R4"), ("B3", "R6"), ("B7", "R2"), ("B7", "R3"), ("B7", "R4"), ("B7", "R6"),
    ("F1", "R3"), ("F1", "R8"), ("ARCHIVE", "R3"), ("ARCHIVE", "R4"), ("UNENROLL", "R3"), ("UNENROLL", "R7"),
    ("TURN_END", "R9"),
}


def _ids(c, sql, *a):
    return [r[0] for r in c.execute(sql, a).fetchall()]


RESOLVE = {
    "org": lambda c, p: [p["org"]], "member": lambda c, p: [p["member"]], "teacher": lambda c, p: [p["teacher"]],
    "new_teacher": lambda c, p: [p["new_teacher"]], "student": lambda c, p: [p["student"]], "klass": lambda c, p: [p["klass"]],
    "code": lambda c, p: [p["code"]], "enrollment": lambda c, p: [p["enrollment"]], "invitation": lambda c, p: [p["invitation"]],
    "profile": lambda c, p: [p["profile"]], "assignment": lambda c, p: [p["assignment"]],
    "conversation": lambda c, p: [p["conversation"]], "turn": lambda c, p: [p["turn"]],
    "classes_of_member": lambda c, p: _ids(c, "SELECT DISTINCT class_id FROM class_enrollments WHERE student_membership_id=%s AND status <> 'removed'", p["member"]),
    "enrollments_of_member": lambda c, p: _ids(c, "SELECT id FROM class_enrollments WHERE student_membership_id=%s AND status <> 'removed'", p["member"]),
    "invitations_of_member": lambda c, p: _ids(c, "SELECT id FROM invitations WHERE membership_id=%s", p["member"]),
    "conversation_of": lambda c, p: _ids(c, "SELECT id FROM conversations WHERE assignment_id=%s AND student_membership_id=%s",
                                         p["assignment"], p["student"]),   # el fixture de F1 la crea antes (F1: ON CONFLICT DO NOTHING)
}


def _fixture(c, opname):
    """Estado en el que la operacion llega a escribir (camino OK / ANONYMIZED). Devuelve params."""
    x = F.base(c)
    if opname == "E8a_student":
        c.execute("UPDATE classes SET status='archived' WHERE id=%s", (x.K3,))
        F.add_enrollment(c, x, x.S1, x.K2, "active"); F.add_enrollment(c, x, x.S1, x.K3, "active")   # residuales (K-7)
        F.add_invitation(c, x, x.K1, x.S1)
        return dict(member=x.S1)
    if opname == "E8a_teacher":
        F.add_invitation(c, x, x.K2, x.PM)
        return dict(member=x.PM)                                         # PM solo tiene K2 archivada
    if opname == "C1": return dict(org=x.org, teacher=x.P1)
    if opname == "C3": return dict(teacher=x.PM, klass=x.K2)
    if opname == "C4": return dict(new_teacher=x.PM, klass=x.K1)
    if opname == "C6": F.add_code(c, x); return dict(student=x.S1, klass=x.K1, code=x.code)
    if opname == "C7": return dict(student=x.S1, klass=x.K1)
    if opname == "C8": return dict(student=x.S1, klass=x.K1, enrollment=F.add_enrollment(c, x, x.S1, x.K1, "pending"))
    if opname == "B3": F.add_invitation(c, x); return dict(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv)
    if opname == "B7":
        F.add_invitation(c, x)
        c.execute("UPDATE memberships SET status='suspended' WHERE id=%s", (x.S1,))
        c.execute("UPDATE profiles SET account_status='pending' WHERE id=%s", (x.prof_S1,))
        return dict(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv)
    if opname == "F1":
        F.add_conversation(c, x, x.S1)
        return dict(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=F.add_enrollment(c, x, x.S1, x.K1, "active"))
    if opname == "ARCHIVE": return dict(teacher=x.P1, klass=x.K1)
    if opname == "UNENROLL": return dict(student=x.S1, klass=x.K1, enrollment=F.add_enrollment(c, x, x.S1, x.K1, "active"))
    if opname == "TURN_END":
        cv = F.add_conversation(c, x, x.S1); return dict(conversation=cv, turn=F.add_turn(c, cv, "reserved"))
    if opname == "F7": return dict(student=x.S1, klass=x.K1)
    raise ValueError(opname)


def _held(fx, pid):
    """Bloqueos de aviso concedidos a `pid`: {(ns, clave_con_signo): modo}."""
    out = {}
    for ns, objid, mode in fx.execute("SELECT classid::int, objid::bigint, mode FROM pg_locks WHERE pid=%s AND locktype='advisory' "
                                      "AND granted AND objsubid=2", (pid,)).fetchall():
        k = objid - (1 << 32) if objid >= (1 << 31) else objid
        prev = out.get((ns, k))
        out[(ns, k)] = "ExclusiveLock" if "ExclusiveLock" in (mode, prev) else mode
    return out


def _akeys(fx, ids):
    if not ids: return {}
    return {str(u): k for u, k in fx.execute("SELECT u, pocg_akey(u) FROM unnest(%s::uuid[]) AS u", (list(ids),)).fetchall()}


def audit_once(rig, opname, skip=()):
    """Ejecuta la operacion y devuelve el registro de auditoria."""
    rec = dict(kind="coverage", scenario=f"COV-audit {opname}", order=("omitido:" + ",".join(skip)) if skip else "completo",
               status=PASS, failures=[], inconclusive=[], sqlstates=[])
    with rig.fx.transaction():
        p = _fixture(rig.fx, opname)
    spec = SPEC[opname]
    pre = {res: RESOLVE[res](rig.fx, p) for _, _, res in spec}
    op = OP_CLASS[opname](skip=skip, label_steps=False, **p)
    h = rig.s1.submit(op.run_hold).result(config.OP_TIMEOUT)
    held = _held(rig.fx, rig.s1.pid) if h["state"] == "held" else {}
    out = rig.s1.submit(op.run_rest).result(config.OP_TIMEOUT)
    after = _held(rig.fx, rig.s1.pid)
    resolved = pre
    keys = _akeys(rig.fx, [u for v in resolved.values() for u in v])
    missing, empty = [], []
    for rank, mode, res in spec:
        ids = resolved.get(res) or []
        if not ids: empty.append(f"{rank}:{res}")
        for u in ids:
            got = held.get((int(rank[1:]), keys[str(u)]))
            ok = got == "ExclusiveLock" or (mode == "C" and got == "ShareLock")
            if not ok:
                missing.append(f"{rank} {mode} {res}={u} (tenia {got})")
    rec.update(op=opname, hold_state=h["state"], result=out["result"], sqlstate=out["sqlstate"], error=out["error"],
               held=sorted(f"{ns}:{k}:{m}" for (ns, k), m in held.items()), missing=missing, held_after_end=len(after))
    if empty:
        rec["inconclusive"].append(f"fixture sin recursos para {empty} (la auditoria no puede comprobarlos)")
    if after:
        rec["failures"].append(f"tx:quedaron {len(after)} bloqueos de aviso tras COMMIT/ROLLBACK")
    if not skip:
        if missing: rec["failures"].append("coverage:faltan bloqueos de SPEC: " + "; ".join(missing))
        want = EXPECTED_RESULT.get(opname, "OK")
        if out["result"] != want or out["sqlstate"]:
            rec["failures"].append(f"coverage:resultado {out['result']}/{out['sqlstate']} (esperado {want}; error={out['error']})")
    else:
        r = skip[0]
        audit_det = any(m.startswith(r + " ") for m in missing)
        guard_det = out["sqlstate"] == "PX001"
        rec.update(audit_detected=audit_det, guard_detected=guard_det, guard_expected=(opname, r) in GUARD_EXPECTED)
        if not audit_det:
            rec["failures"].append(f"coverage:la auditoria NO detecto la omision de {r}")
        if (opname, r) in GUARD_EXPECTED and not guard_det:
            rec["failures"].append(f"coverage:la guardia NO bloqueo la escritura sin {r} (resultado {out['result']}/{out['sqlstate']})")
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    return rec


def static_checks():
    """Exhaustividad de SPEC frente a las subclases de Op y ausencia de bloqueos de aviso de SESION en las fuentes."""
    rec = dict(kind="coverage", scenario="COV-static", order="-", status=PASS, failures=[], inconclusive=[], sqlstates=[])
    names = {cls.name for cls in vars(OPS).values() if isinstance(cls, type) and issubclass(cls, Op) and cls is not Op}
    covered = {OP_CLASS[k].name for k in SPEC}
    rec["op_classes"] = sorted(names); rec["spec_ops"] = sorted(SPEC)
    if names - covered:
        rec["failures"].append(f"coverage:operaciones sin entrada en SPEC: {sorted(names - covered)}")
    pat = re.compile(r"pg_(try_)?advisory_(un)?lock(_shared)?\s*\(")
    hits = []
    for d in ("pocg", "sql", "scripts"):
        for dp, _, fs in os.walk(os.path.join(ROOT, d)):
            for fn in fs:
                if not fn.endswith((".py", ".sql", ".sh")) or fn == "coverage.py": continue
                for i, line in enumerate(open(os.path.join(dp, fn), encoding="utf-8"), 1):
                    if pat.search(line): hits.append(f"{os.path.relpath(os.path.join(dp, fn), ROOT)}:{i}")
    rec["session_level_calls"] = hits
    if hits:
        rec["failures"].append(f"coverage:bloqueos de aviso de SESION en {hits} (solo se permiten los _xact_)")
    xact_used = OPS.MECH == "advisory"
    rec["note"] = "coverage.py usa bloqueos de sesion SOLO en TX-9 (contraste deliberado)"
    rec["status"] = FAIL if rec["failures"] else PASS
    return rec


# ------------------------------------------------------------------ 3. naturaleza transaccional
def _try(c, ns, k):
    """Intenta el bloqueo exclusivo en una transaccion corta; True si se concede (y lo suelta al terminar)."""
    c.execute("BEGIN"); r = c.execute("SELECT pg_try_advisory_xact_lock(%s, %s)", (ns, k)).fetchone()[0]; c.execute("ROLLBACK")
    return r


def _lockx(c, ns, k):
    c.execute("SELECT pocg_alock(%s, ARRAY[%s]::int[], false)", (ns, k))


def tx_tests(rig):
    out = []
    K = 123456789

    def case(name, fn):
        rec = dict(kind="coverage", scenario=name, order="-", status=PASS, failures=[], inconclusive=[], sqlstates=[])
        try:
            fn(rec)
        except Exception as e:
            rec["inconclusive"].append(f"{type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-800:]
        finally:
            try: rig.reset()
            except Exception: rig.recover()
        rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
        out.append(rec)

    def chk(rec, cond, msg):
        if not cond: rec["failures"].append("tx:" + msg)

    def tx1(rec):   # COMMIT
        rig.s1.submit(lambda c: (c.execute("BEGIN"), _lockx(c, 3, K))).result(30)
        held = rig.s2.submit(_try, 3, K).result(30)
        rig.s1.submit(lambda c: c.execute("COMMIT")).result(30)
        free = rig.s2.submit(_try, 3, K).result(30)
        rec.update(held_during=not held, free_after=free, left=len(_held(rig.fx, rig.s1.pid)))
        chk(rec, not held, "el bloqueo no excluia antes del COMMIT"); chk(rec, free and rec["left"] == 0, "sigue tomado tras COMMIT")
    case("TX-1 liberacion tras COMMIT", tx1)

    def tx2(rec):   # ROLLBACK
        rig.s1.submit(lambda c: (c.execute("BEGIN"), _lockx(c, 3, K))).result(30)
        held = rig.s2.submit(_try, 3, K).result(30)
        rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
        free = rig.s2.submit(_try, 3, K).result(30)
        rec.update(held_during=not held, free_after=free)
        chk(rec, not held, "no excluia"); chk(rec, free, "sigue tomado tras ROLLBACK")
    case("TX-2 liberacion tras ROLLBACK", tx2)

    def tx3(rec):   # error SQL: la transaccion abortada conserva el bloqueo hasta ROLLBACK
        def f(c):
            c.execute("BEGIN"); _lockx(c, 3, K)
            try: c.execute("SELECT 1/0")
            except psycopg.Error as e: return e.sqlstate
        st = rig.s1.submit(f).result(30)
        held_aborted = not rig.s2.submit(_try, 3, K).result(30)
        rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
        free = rig.s2.submit(_try, 3, K).result(30)
        rec.update(error_sqlstate=st, held_while_aborted=held_aborted, free_after_rollback=free)
        chk(rec, st == "22012", f"error inesperado {st}"); chk(rec, free, "sigue tomado tras ROLLBACK del error")
    case("TX-3 error dentro de la transaccion", tx3)

    def tx4(rec):   # excepcion real de una operacion (guardia PX001 en E8a sin R3): el arnes hace ROLLBACK y no queda nada
        with rig.fx.transaction():
            p = _fixture(rig.fx, "E8a_student")
        op = E8a(skip=("R3",), label_steps=False, **p)
        out = rig.s1.submit(op.run_all).result(config.OP_TIMEOUT)
        left = _held(rig.fx, rig.s1.pid)
        rec.update(sqlstate=out["sqlstate"], left=len(left))
        chk(rec, out["sqlstate"] == "PX001", f"se esperaba PX001, se obtuvo {out['sqlstate']}")
        chk(rec, not left, f"quedaron {len(left)} bloqueos tras la excepcion")
    case("TX-4 excepcion de una operacion", tx4)

    def tx5(rec):   # subtransacciones: ROLLBACK TO SAVEPOINT y bloque EXCEPTION de plpgsql
        def f(c):
            c.execute("BEGIN"); c.execute("SAVEPOINT a"); _lockx(c, 3, K); c.execute("ROLLBACK TO SAVEPOINT a")
        rig.s1.submit(f).result(30)
        free_sp = rig.s2.submit(_try, 3, K).result(30)
        rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
        def g(c):
            c.execute("BEGIN")
            c.execute("DO $$ BEGIN BEGIN PERFORM pocg_alock(3, ARRAY[123456789], false); PERFORM 1/0; "
                      "EXCEPTION WHEN division_by_zero THEN NULL; END; END $$")
        rig.s1.submit(g).result(30)
        free_exc = rig.s2.submit(_try, 3, K).result(30)
        rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
        def h(c):   # bloqueo tomado en subtransaccion que se CONFIRMA (RELEASE): pasa a la transaccion padre
            c.execute("BEGIN"); c.execute("SAVEPOINT a"); _lockx(c, 3, K); c.execute("RELEASE SAVEPOINT a")
        rig.s1.submit(h).result(30)
        held_rel = not rig.s2.submit(_try, 3, K).result(30)
        rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
        rec.update(released_by_rollback_to_savepoint=free_sp, released_by_plpgsql_exception=free_exc, kept_after_release_savepoint=held_rel)
        # comportamiento observado que se DOCUMENTA (implicacion: tomar los bloqueos fuera de bloques EXCEPTION)
        chk(rec, held_rel, "un bloqueo de una subtransaccion confirmada no paso a la transaccion padre")
        rec["implication"] = ("un bloqueo tomado dentro de una subtransaccion que se deshace (SAVEPOINT/EXCEPTION) "
                              + ("SE LIBERA" if (free_sp and free_exc) else "NO se libera")
                              + ": las funciones reales deben tomar los bloqueos fuera de bloques EXCEPTION")
    case("TX-5 subtransacciones", tx5)

    def tx6(rec):   # cancelacion mientras espera
        s0 = db.Session(rig.schema, "T0", 30000, guard=False)
        try:
            s0.submit(lambda c: (c.execute("BEGIN"), _lockx(c, 3, K))).result(30)
            K2 = K + 1
            def waiter(c):
                c.execute("BEGIN"); _lockx(c, 3, K2)
                try: _lockx(c, 3, K); return "concedido"
                except psycopg.Error as e: return e.sqlstate
            f = rig.s1.submit(waiter)
            obs = rig.obs.wait_blocked(rig.s1.pid, s0.pid, f, None, config.T_MAX_HARNESS)
            rig.fx.execute("SELECT pg_cancel_backend(%s)", (rig.s1.pid,))
            st = f.result(30)
            k2_held = not rig.s2.submit(_try, 3, K2).result(30)
            rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
            k2_free = rig.s2.submit(_try, 3, K2).result(30)
            waiting_left = rig.fx.execute("SELECT count(*) FROM pg_locks WHERE pid=%s AND NOT granted", (rig.s1.pid,)).fetchone()[0]
            s0.submit(lambda c: c.execute("COMMIT")).result(30)
            k_free = rig.s2.submit(_try, 3, K).result(30)
            rec.update(observed=obs["status"], sqlstate=st, k2_held_after_cancel=k2_held, k2_free_after_rollback=k2_free,
                       waiting_entries_left=waiting_left, k_free_after_holder_commit=k_free)
            chk(rec, obs["status"] == "blocked", "no se observo la espera"); chk(rec, st == "57014", f"cancelacion dio {st}")
            chk(rec, k2_free and k_free and waiting_left == 0, "quedaron bloqueos o esperas tras cancelar y deshacer")
        finally:
            s0.close()
    case("TX-6 cancelacion en espera", tx6)

    def tx7(rec):   # cancelacion mientras ejecuta con el bloqueo tomado
        f = rig.s1.submit(lambda c: (c.execute("BEGIN"), _lockx(c, 3, K), _sleep(c))[2])
        t0 = time.monotonic()
        while time.monotonic() - t0 < 5:
            r = rig.fx.execute("SELECT state, left(query, 40) FROM pg_stat_activity WHERE pid=%s", (rig.s1.pid,)).fetchone()
            if r and r[0] == "active" and "pg_sleep" in (r[1] or ""): break
            time.sleep(0.005)
        rig.fx.execute("SELECT pg_cancel_backend(%s)", (rig.s1.pid,))
        st = f.result(30)
        held = not rig.s2.submit(_try, 3, K).result(30)
        rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
        free = rig.s2.submit(_try, 3, K).result(30)
        rec.update(sqlstate=st, held_until_rollback=held, free_after_rollback=free)
        chk(rec, st == "57014", f"cancelacion dio {st}"); chk(rec, free, "sigue tomado tras ROLLBACK")
    case("TX-7 cancelacion en ejecucion", tx7)

    def tx8(rec):   # terminacion de la conexion
        rig.s1.submit(lambda c: (c.execute("BEGIN"), _lockx(c, 3, K))).result(30)
        pid = rig.s1.pid
        rig.fx.execute("SELECT pg_terminate_backend(%s)", (pid,))
        t0 = time.monotonic(); free = False
        while time.monotonic() - t0 < 10 and not free:
            free = rig.s2.submit(_try, 3, K).result(30)
            if not free: time.sleep(0.01)
        rec.update(free_after_terminate=free, seconds=time.monotonic() - t0)
        chk(rec, free, "el bloqueo sobrevivio a la terminacion de la sesion")
        rig.recover()
    case("TX-8 terminacion de la sesion", tx8)

    def tx9(rec):   # contraste: un bloqueo de SESION sobrevive al COMMIT (por eso el protocolo solo usa _xact_)
        def f(c):
            c.execute("SELECT pg_advisory_lock(3, %s)", (K,))   # deliberado: contraste
            c.execute("BEGIN"); c.execute("COMMIT")
        rig.s1.submit(f).result(30)
        held = not rig.s2.submit(_try, 3, K).result(30)
        rig.s1.submit(lambda c: c.execute("SELECT pg_advisory_unlock(3, %s)", (K,))).result(30)
        rec.update(session_lock_survives_commit=held)
        chk(rec, held, "comportamiento inesperado del bloqueo de sesion")
    case("TX-9 contraste: bloqueo de sesion", tx9)
    return out


def _sleep(c):
    try:
        c.execute("SELECT pg_sleep(30)"); return "sin_cancelar"
    except psycopg.Error as e:
        return e.sqlstate


# ------------------------------------------------------------------ 4. colisiones
def akey_py(u):
    v = int(hashlib.md5(str(u).encode()).hexdigest()[:8], 16)
    return v - (1 << 32) if v >= (1 << 31) else v


class CollisionPool:
    """Pares de uuid v4 DISTINTOS con la misma pocg_akey, por busqueda determinista (semilla). Cada par se usa una sola vez
    (ids nuevos por iteracion, C.4)."""

    def __init__(self, seed, need):
        rng = random.Random(f"{seed}:collisions")
        self.pairs = []
        n = 0
        raw = bytearray(); keys = array.array("I")
        target = int(((need * 2.0 ** 33) ** 0.5) * 1.15) + 100_000      # pares esperados ~ n^2 / 2^33
        while len(self.pairs) < need:
            for _ in range(target - n):
                u = uuid.UUID(int=rng.getrandbits(128), version=4)
                raw += u.bytes
                keys.append(int(hashlib.md5(str(u).encode()).hexdigest()[:8], 16))
            n = target
            order = sorted(range(len(keys)), key=keys.__getitem__)
            self.pairs = []
            i = 0
            while i < len(order) - 1:
                a, b = order[i], order[i + 1]
                if keys[a] == keys[b]:
                    self.pairs.append((uuid.UUID(bytes=bytes(raw[16 * a:16 * a + 16])), uuid.UUID(bytes=bytes(raw[16 * b:16 * b + 16]))))
                    i += 2
                else:
                    i += 1
            del order
            target = int(target * 1.2)
        self.generated = n
        self.i = 0
        self.lock = threading.Lock()

    def take(self):
        with self.lock:
            p = self.pairs[self.i]; self.i += 1
            return p


def col_scenarios(pool):
    """CON-39-col: K3 colisiona con K2 y S1 esta inscrito en las dos (archivadas): el paso R4 de E8a toma UNA clave para dos
    clases; C3 sobre K2 debe seguir excluido. CON-37a-col: S2 colisiona con S1; C7(S2) no comparte recurso con E8a(S1)
    pero comparte clave: contencion FALSA esperada (bloqueo en R3), resultados independientes del orden."""
    def s39col(c):
        k2, k3 = pool.take()
        x = F.base(c, ids={"K2": k2, "K3": k3})
        c.execute("UPDATE classes SET status='archived' WHERE id=%s", (x.K3,))
        x.E = F.add_enrollment(c, x, x.S1, x.K2, "active")
        x.E3 = F.add_enrollment(c, x, x.S1, x.K3, "active")
        return x

    def s37col(c):
        s1, s2 = pool.take()
        x = F.base(c, ids={"S1": s1, "S2": s2})
        return x

    def p37col(c, x, order, o1, o2):
        n = c.execute("SELECT count(*) FROM class_enrollments WHERE student_membership_id=%s AND class_id=%s", (x.S2, x.K1)).fetchone()[0]
        a = c.execute("SELECT anonymized_at IS NOT NULL FROM memberships WHERE id=%s", (x.S1,)).fetchone()[0]
        return [] if (n, a) == (1, True) else [f"post: (inscripcion S2/K1, S1 anonimizado)=({n},{a}), esperado (1, True)"]

    return [
        Scn("CON-39-col", s39col, lambda x: C3(teacher=x.PM, klass=x.K2), lambda x: x.S1,
            {"A": ("DEFERRED(active_enrollment)", "OK"), "B": ("ANONYMIZED", "OK")},
            {"A": ("T1", "R4"), "B": ("T2", "R4")}, p39),
        Scn("CON-37a-col", s37col, lambda x: C7(student=x.S2, klass=x.K1), lambda x: x.S1,
            {"A": ("ANONYMIZED", "OK"), "B": ("ANONYMIZED", "OK")},
            {"A": ("T1", "R3"), "B": ("T2", "R3")}, p37col),
    ]


def col_static(rig, pool):
    """COL-0: la clave de Python coincide con pocg_akey en el servidor; COL-2: espacios de nombres por tabla aislados."""
    out = []
    rec = dict(kind="coverage", scenario="COL-0 claves", order="-", status=PASS, failures=[], inconclusive=[], sqlstates=[])
    sample = [p for pr in pool.pairs[:50] for p in pr] + [uuid.uuid4() for _ in range(200)]
    srv = _akeys(rig.fx, sample)
    bad = [str(u) for u in sample if srv[str(u)] != akey_py(u)]
    same = all(srv[str(a)] == srv[str(b)] for a, b in pool.pairs[:50])
    rec.update(checked=len(sample), mismatches=bad[:5], pairs_collide_in_server=same, uuids_generated=pool.generated, pairs_found=len(pool.pairs))
    if bad or not same: rec["failures"].append("collision:la clave de Python no coincide con pocg_akey o los pares no colisionan")
    rec["status"] = FAIL if rec["failures"] else PASS
    out.append(rec)
    rec = dict(kind="coverage", scenario="COL-2 espacios de nombres", order="-", status=PASS, failures=[], inconclusive=[], sqlstates=[])
    rig.s1.submit(lambda c: (c.execute("BEGIN"), _lockx(c, 3, 777))).result(30)
    other_ns = rig.s2.submit(_try, 4, 777).result(30)
    same_ns = rig.s2.submit(_try, 3, 777).result(30)
    rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
    rec.update(other_namespace_free=other_ns, same_namespace_blocked=not same_ns)
    if not other_ns or same_ns: rec["failures"].append("collision:los espacios de nombres no aislan como se espera")
    rec["status"] = FAIL if rec["failures"] else PASS
    out.append(rec)
    return out


def col_deadlock(rig, pool, reps, seed):
    """COL-4: dos transacciones toman en UN paso conjuntos con ids en orden inverso y una colision dentro del conjunto
    ({c, a} frente a {b, c}, a y b con la misma clave). Con pocg_alock (orden por clave) no debe haber 40P01."""
    rec = dict(kind="coverage", scenario="COL-4 orden por clave", order="-", status=PASS, failures=[], inconclusive=[], sqlstates=[])
    a, b = pool.take(); cid = uuid.uuid4()
    ka, kb, kc = akey_py(a), akey_py(b), akey_py(cid)
    rng = random.Random(f"{seed}:col4")
    n40 = 0; done = 0
    try:
        for i in range(reps):
            bar = threading.Barrier(2)
            def t(keys, d):
                def f(c):
                    c.execute("BEGIN"); bar.wait(10); time.sleep(d)
                    try:
                        c.execute("SELECT pocg_alock(4, %s::int[], false)", (keys,)); time.sleep(0.001); c.execute("COMMIT"); return None
                    except psycopg.Error as e:
                        c.execute("ROLLBACK"); return e.sqlstate
                return f
            f1 = rig.s1.submit(t([kc, ka], rng.uniform(0, 0.002))); f2 = rig.s2.submit(t([kb, kc], rng.uniform(0, 0.002)))
            r = [f1.result(30), f2.result(30)]
            n40 += r.count("40P01"); done += 1
            if any(x and x != "40P01" for x in r): rec["failures"].append(f"sqlstate inesperado {r}")
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}")
    rec.update(reps=done, deadlocks=n40, keys=[ka, kb, kc], ids=[str(a), str(b), str(cid)])
    if n40: rec["failures"].append(f"deadlock:{n40} x 40P01 con orden por clave")
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    return rec


# ------------------------------------------------------------------ etapa
def run_stage(run_, prof, seed, writer):
    """Devuelve el resumen; si el mecanismo no es advisory, la etapa no aplica."""
    if OPS.MECH != "advisory":
        rec = dict(kind="coverage", scenario="COV", order="-", status="NOT_APPLICABLE",
                   note="la auditoria por pg_locks y la guardia solo aplican a bloqueos de aviso; rows/gate se cubren con mutaciones")
        writer.write(rec)
        return dict(applicable=False)
    rig = db.Rig(run_.schema)
    recs = []
    try:
        recs.append(static_checks())
        for opname in SPEC:
            for i in range(prof.cov_reps):
                recs.append(audit_once(rig, opname))
                for rank, _, _ in SPEC[opname]:
                    recs.append(audit_once(rig, opname, skip=(rank,)))
                rig.reset()
        recs += tx_tests(rig)
        need = 2 * prof.col_det_reps * 2 + 2 * prof.col_race_reps + 60
        t0 = time.monotonic(); pool = CollisionPool(seed, need)
        recs += col_static(rig, pool)
        recs[-1]["pool_seconds"] = time.monotonic() - t0
        col = {}
        for scn in col_scenarios(pool):
            cells = {"A": [], "B": [], "race": []}
            for order in "AB":
                for it in range(prof.col_det_reps):
                    r = det.run_det_iteration(rig, scn, order, it); r["kind"] = "coverage-col"; writer.write(r); cells[order].append(r["status"])
            for it in range(prof.col_race_reps):
                r = det.run_race_iteration(rig, scn, it, seed); r["kind"] = "coverage-col"; writer.write(r); cells["race"].append(r["status"])
            col[scn.id] = {k: {s: v.count(s) for s in (PASS, FAIL, INCONCLUSIVE)} for k, v in cells.items()}
        recs.append(col_deadlock(rig, pool, prof.col_dl_reps, seed))
    finally:
        rig.close()
    for r in recs: writer.write(r)
    grp = lambda pref: [r for r in recs if r["scenario"].startswith(pref)]
    st = lambda rs: dict(n=len(rs), PASS=sum(r["status"] == PASS for r in rs), FAIL=sum(r["status"] == FAIL for r in rs),
                         INCONCLUSIVE=sum(r["status"] == INCONCLUSIVE for r in rs))
    audits = grp("COV-audit")
    neg = [r for r in audits if r["order"] != "completo"]
    return dict(applicable=True, static=st(grp("COV-static")), audit_positive=st([r for r in audits if r["order"] == "completo"]),
                audit_negative=st(neg), guard_detected=sum(1 for r in neg if r.get("guard_detected")),
                guard_expected=sum(1 for r in neg if r.get("guard_expected")),
                tx=st(grp("TX-")), tx_detail={r["scenario"]: r["status"] for r in grp("TX-")},
                tx5_implication=next((r.get("implication") for r in grp("TX-5")), None),
                collisions_static=st(grp("COL-0") + grp("COL-2")), collisions_scenarios=col, collisions_deadlock=st(grp("COL-4")),
                col4=next(({k: r.get(k) for k in ("reps", "deadlocks")} for r in grp("COL-4")), None))
