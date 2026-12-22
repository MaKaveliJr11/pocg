"""INT-V14-perm (docs/ENMIENDA_v038_4c.md E5): candado permanente de V14 (T-V14-1/2, disparadores diferidos al commit).

Esquema propio; guardia DESACTIVADA en todas las conexiones (el candado no depende de pocg.guard). Partes:
  1. Secuenciales: cada escritura que viola V14 la rechaza el commit con 23514 y la restriccion esperada, con pocg_app y con
     pocg_fixture; las secuencias legitimas de una transaccion (cambiar una fila y despues la otra) se confirman; pocg_inject con
     replica la salta (unica via de corrupcion, DR6-3b).
  2. Concurrencia sin coordinar (dos sesiones, sin guardia ni bloqueos de aviso): ninguna intercalacion deja V14 rota.
  3. Controles negativos: con cada disparador quitado, o sin el FOR SHARE de T-V14-1, la parte correspondiente debe FALLAR.
Veredictos: PASS | FAIL | ARNES_INVALIDO. Uso: python -m pocg.int_v14perm [--out DIR]"""
import argparse, datetime, hashlib, json, os, threading, time, uuid
import psycopg
from . import pgconn
from . import config, install
from .int_v13perm import run_as

U = lambda: str(uuid.uuid4())
R = "v14_enrollment_membership"            # T-V14-1
M = "v14_membership_enrollments"           # T-V14-2


class World:
    """Organizacion, profesor, clases K y K2, y miembros de estudiante con perfil active, creados con pocg_fixture (estados legales)."""
    def __init__(self, schema):
        self.schema = schema
        self.fx = install.connect_as("fixture", schema, app_name="v14-fixtures")
        self.org = U(); self.fx.execute("INSERT INTO organizations VALUES (%s,'active')", (self.org,))
        t, pt = U(), self.profile()
        self.fx.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'teacher','active')",
                        (t, self.org, pt))
        self.K, self.K2 = U(), U()
        for k in (self.K, self.K2):
            self.fx.execute("INSERT INTO classes (id, organization_id, teacher_membership_id, status) VALUES (%s,%s,%s,'active')",
                            (k, self.org, t))

    def profile(self):
        p = U(); self.fx.execute("INSERT INTO profiles VALUES (%s,'active')", (p,)); return p

    def member(self, status):
        m = U()
        self.fx.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'student',%s)",
                        (m, self.org, self.profile(), status))
        return m

    def enroll(self, m, status, klass=None):
        e = U()
        self.fx.execute("INSERT INTO class_enrollments (id, class_id, student_membership_id, status) VALUES (%s,%s,%s,%s)",
                        (e, klass or self.K, m, status))
        return e

    def close(self):
        self.fx.close()


INS = "INSERT INTO class_enrollments (id, class_id, student_membership_id, status) VALUES (%s,%s,%s,%s)"
UPD_E = "UPDATE class_enrollments SET status=%s WHERE id=%s"
UPD_M = "UPDATE memberships SET status=%s WHERE id=%s"


def seq_cases(w):
    """[(id, rol, pasos, esperado, restriccion)]: esperado 'ok' o '23514'."""
    out = []
    for role in ("app", "fixture"):
        m_p, m_r = w.member("pending"), w.member("removed")
        out += [(f"neg-ins-active-of-pending-{role}", role, [(INS, (U(), w.K, m_p, "active"))], "23514", R),
                (f"neg-ins-pending-of-removed-{role}", role, [(INS, (U(), w.K, m_r, "pending"))], "23514", R),
                (f"neg-ins-active-of-removed-{role}", role, [(INS, (U(), w.K2, m_r, "active"))], "23514", R)]
        m = w.member("pending"); e = w.enroll(m, "pending")
        out.append((f"neg-upd-enr-pending-to-active-{role}", role, [(UPD_E, ("active", e))], "23514", R))
        m = w.member("active"); w.enroll(m, "active")
        out.append((f"neg-upd-mem-active-to-pending-{role}", role, [(UPD_M, ("pending", m))], "23514", M))
        m = w.member("active"); w.enroll(m, "pending")
        out.append((f"neg-upd-mem-active-to-removed-{role}", role, [(UPD_M, ("removed", m))], "23514", M))
        m1, m2 = w.member("active"), w.member("removed"); e = w.enroll(m1, "pending")
        out.append((f"neg-upd-enr-move-to-removed-{role}", role,
                    [("UPDATE class_enrollments SET student_membership_id=%s WHERE id=%s", (m2, e))], "23514", R))
        # la violacion intermedia que se corrige DENTRO de la misma transaccion no se rechaza (diferido)
        m = w.member("pending"); e = w.enroll(m, "pending")
        out.append((f"pos-c8-like-{role}", role, [(UPD_E, ("active", e)), (UPD_M, ("active", m))], "ok", None))
        m = w.member("active"); e = w.enroll(m, "active")
        out.append((f"pos-e8a-like-mem-first-{role}", role, [(UPD_M, ("removed", m)), (UPD_E, ("removed", e))], "ok", None))
        m = w.member("pending")
        out.append((f"pos-b7-like-{role}", role, [(INS, (U(), w.K, m, "active")), (UPD_M, ("active", m))], "ok", None))
        m = w.member("pending"); e = w.enroll(m, "pending")
        out.append((f"pos-cancel-pending-like-{role}", role, [(UPD_M, ("removed", m)), (UPD_E, ("removed", e))], "ok", None))
        m = w.member("suspended")
        out.append((f"pos-suspended-active-{role}", role, [(INS, (U(), w.K, m, "active"))], "ok", None))
        # la violacion que se crea y NO se corrige, aunque haya pasos legales despues
        m = w.member("pending"); e = w.enroll(m, "pending")
        out.append((f"neg-violation-persists-{role}", role, [(UPD_M, ("active", m)), (UPD_E, ("active", e)), (UPD_M, ("pending", m))],
                    "23514", M))
    return out


def judge(got, exp, cons):
    if exp == "ok":
        return "PASS" if got["outcome"] == "ok" else ("ARNES_INVALIDO" if got.get("sqlstate") == "42501" else "FAIL")
    if got["outcome"] == "ok":
        return "FAIL"
    if got.get("sqlstate") in ("42501", "23503"):
        return "ARNES_INVALIDO"
    return "PASS" if got["sqlstate"] == exp and got.get("constraint") == cons else "FAIL"


def run_seq(schema, w):
    res = []
    for cid, role, steps, exp, cons in seq_cases(w):
        got = run_as(role, schema, steps)
        res.append(dict(part="seq", case=cid, role=role, expected=exp, constraint=cons, got=got, verdict=judge(got, exp, cons)))
    # replica (pocg_inject) salta el candado: corrupcion explicita y verificada
    m = w.member("pending")
    try:
        install.inject_corruption(schema, [(INS, (U(), w.K, m, "active"), "class_enrollments", 1)])
        n = w.fx.execute("SELECT count(*) FROM class_enrollments e JOIN memberships mm ON mm.id = e.student_membership_id "
                         "WHERE mm.id=%s AND e.status='active'", (m,)).fetchone()[0]
        v = "PASS" if n == 1 else "FAIL"; got = {"outcome": "ok", "rows": n}
    except Exception as e:
        v, got = "FAIL", {"outcome": "error", "message": str(e)[:200]}
    res.append(dict(part="seq", case="byp-inject-replica", role="inject", expected="ok", got=got, verdict=v))
    return res


def _blocked(obs, pid, timeout=5.0):
    """True si la sesion pid espera un bloqueo de FILA o de transaccion (no de aviso)."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = obs.execute("SELECT wait_event_type, wait_event FROM pg_stat_activity WHERE pid=%s", (pid,)).fetchone()
        if r and r[0] == "Lock" and r[1] in ("transactionid", "tuple"):
            return True
        time.sleep(0.02)
    return False


def _final_v14(w, m):
    return w.fx.execute("SELECT count(*) FROM class_enrollments e JOIN memberships mm ON mm.id = e.student_membership_id "
                        "WHERE mm.id=%s AND ((mm.status='pending' AND e.status='active') OR "
                        "(mm.status='removed' AND e.status IN ('pending','active')))", (m,)).fetchone()[0]


def conc_case(schema, w, cid):
    """Dos sesiones pocg_app sin guardia. Devuelve dict con verdict.
    C1: A cambia la membresia a pending (sin confirmar); B da de alta una inscripcion active y confirma -> B espera a A (FOR
        SHARE) y falla; A confirma.
    C2: B da de alta la inscripcion (sin confirmar); A cambia la membresia y confirma (no ve la fila de B); B confirma -> B falla.
    C3: B con SET CONSTRAINTS ALL IMMEDIATE (la comprobacion corre en la sentencia y deja el FOR SHARE tomado); A cambia la
        membresia -> A espera a B; B confirma; A falla al confirmar. Sin el FOR SHARE, A pasaria y V14 quedaria rota.
    Exito: V14 intacta al final y una de las dos transacciones rechazada con 23514."""
    m = w.member("active")
    a = install.connect_as("app", schema, app_name=f"v14:{cid}:A"); b = install.connect_as("app", schema, app_name=f"v14:{cid}:B")
    obs = install.connect_as("observer", schema, app_name="v14-obs")
    out = {"part": "conc", "case": cid, "membership": m}
    errs = {}
    try:
        apid, bpid = pgconn.backend_pid(a), pgconn.backend_pid(b)
        a.execute("BEGIN"); b.execute("BEGIN")
        if cid == "C1":
            a.execute(UPD_M, ("pending", m))
            b.execute(INS, (U(), w.K, m, "active"))
            th = threading.Thread(target=lambda: _commit(b, errs, "B")); th.start()
            out["b_waited"] = _blocked(obs, bpid)
            _commit(a, errs, "A"); th.join(10)
        elif cid == "C2":
            b.execute(INS, (U(), w.K, m, "active"))
            a.execute(UPD_M, ("pending", m)); _commit(a, errs, "A")
            _commit(b, errs, "B")
        elif cid == "C3":
            b.execute("SET CONSTRAINTS ALL IMMEDIATE")
            b.execute(INS, (U(), w.K, m, "active"))
            th = threading.Thread(target=lambda: (_exec(a, UPD_M, ("pending", m), errs, "A") and _commit(a, errs, "A"))); th.start()
            out["a_waited"] = _blocked(obs, apid)
            _commit(b, errs, "B"); th.join(10)
        out["errors"] = errs
        out["v14_broken"] = _final_v14(w, m)
        rejected = [k for k, v in errs.items() if v == "23514"]
        others = [f"{k}:{v}" for k, v in errs.items() if v != "23514"]
        out["verdict"] = "PASS" if out["v14_broken"] == 0 and len(rejected) == 1 and not others else "FAIL"
        if others:
            out["verdict"] = "ARNES_INVALIDO" if any("42501" in o for o in others) else "FAIL"
    finally:
        for c in (a, b, obs):
            try: c.close()
            except Exception: pass
    return out


def _exec(c, sql, params, errs, who):
    try:
        c.execute(sql, params); return True
    except psycopg.Error as e:
        errs[who] = e.sqlstate
        try: c.execute("ROLLBACK")
        except Exception: pass
        return False


def _commit(c, errs, who):
    try:
        c.execute("COMMIT"); return True
    except psycopg.Error as e:
        errs[who] = e.sqlstate
        return False


def suite(schema, reps):
    w = World(schema)
    try:
        res = run_seq(schema, w)
        for cid in ("C1", "C2", "C3"):
            for it in range(reps):
                r = conc_case(schema, w, cid); r["iteration"] = it; res.append(r)
    finally:
        w.close()
    return res


MUTANTS = {   # nombre: (SQL de debilitamiento con el rol propietario, prefijos de casos que DEBEN dejar de pasar)
    "sin-T-V14-1": ("DROP TRIGGER pocg_a_v14_enrollment ON class_enrollments", ["neg-ins-", "neg-upd-enr-"]),
    # C2 no: en C2 la que confirma DESPUES es la inscripcion, y T-V14-1 basta. En C3 confirma despues la membresia.
    "sin-T-V14-2": ("DROP TRIGGER pocg_a_v14_membership ON memberships", ["neg-upd-mem-", "neg-violation-persists", "C3"]),
    "sin-FOR-SHARE": (None, ["C3"]),
}


def _no_for_share(schema):
    src = open(os.path.join(os.path.dirname(__file__), "..", "sql", "v14_permanent.sql")).read()
    i = src.index("CREATE FUNCTION pocg_v14_enrollment_check()"); j = src.index("CREATE CONSTRAINT TRIGGER pocg_a_v14_enrollment")
    return src[i:j].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION").replace(" FOR SHARE'", "'")


def run_mutant(name, reps):
    schema = "pocg_v14m_" + hashlib.sha1(f"{name}{time.time()}".encode()).hexdigest()[:8]
    install.install_schema(schema)
    try:
        sql, must_fail = MUTANTS[name]
        with pgconn.connect(config.ADMIN_DSN, autocommit=True) as a:
            a.execute("SET ROLE pocg_owner"); a.execute(f"SET search_path = {schema}")
            a.execute(sql if sql else _no_for_share(schema))
        res = suite(schema, reps)
    finally:
        install.drop_schema(schema)
    targeted = [r for r in res if any(r["case"].startswith(p) for p in must_fail)]
    detected = bool(targeted) and all(any(r2["verdict"] != "PASS" for r2 in targeted if r2["case"] == c)
                                      for c in {r["case"] for r in targeted})
    return dict(mutant=name, targeted_cases=sorted({r["case"] for r in targeted}),
                failing=sorted({r["case"] for r in targeted if r["verdict"] != "PASS"}), detected=detected)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out"); ap.add_argument("--reps", type=int, default=5)
    a = ap.parse_args()
    schema = "pocg_v14p_" + hashlib.sha1(str(time.time()).encode()).hexdigest()[:8]
    install.install_schema(schema)
    try:
        res = suite(schema, a.reps)
    finally:
        install.drop_schema(schema)
    tot = {}
    for r in res:
        tot[r["verdict"]] = tot.get(r["verdict"], 0) + 1
    for r in res:
        if r["verdict"] != "PASS":
            print("NO PASS:", json.dumps(r, ensure_ascii=False)[:400])
    muts = [run_mutant(n, a.reps) for n in MUTANTS]
    for mt in muts:
        print(f"control {mt['mutant']:14s} detectado={mt['detected']} fallan={mt['failing']}")
    verdict = "APROBADO" if set(tot) == {"PASS"} and all(m["detected"] for m in muts) else "NO APROBADO"
    summary = dict(stage="INT-V14-perm", totals=tot, n=len(res), controls=muts, verdict=verdict,
                   when=datetime.datetime.now().isoformat(timespec="seconds"))
    print("TOTAL", tot, "->", verdict)
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, "INT_V14_PERM.jsonl"), "w") as f:
            for r in res: f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
        with open(os.path.join(a.out, "INT_V14_PERM_summary.json"), "w") as f:
            json.dump(summary, f, ensure_ascii=False, indent=1, default=str)


if __name__ == "__main__":
    main()
