"""INT-V13-perm (docs/DISENO_v038.md §22.2 y §12.3.2): restricciones permanentes de V13 y separacion de roles.
Esquema propio; cada caso registra el resultado real (SQLSTATE y nombre de restriccion) y el veredicto:
  PASS | FAIL | ARNES_INVALIDO | PENDIENTE (depende de una etapa posterior; no cuenta como PASS).
Uso: python -m pocg.int_v13perm [--out DIR] [--keep]"""
import argparse, datetime, hashlib, json, os, sys, threading, time, uuid
import psycopg
from . import pgconn
from . import config, install

U = lambda: str(uuid.uuid4())


class Ctx:
    def __init__(self, schema):
        self.schema = schema
        self.fx = install.connect_as("fixture", schema, app_name="fixtures")

    def org(self):
        o = U(); self.fx.execute("INSERT INTO organizations VALUES (%s,'active')", (o,)); return o

    def profile(self, status):
        p = U(); self.fx.execute("INSERT INTO profiles VALUES (%s,%s)", (p, status)); return p

    def membership(self, org, user, status, anonymized=False, role="student"):
        m = U()
        self.fx.execute("INSERT INTO memberships (id, organization_id, user_id, role, status, anonymized_at) "
                        "VALUES (%s,%s,%s,%s,%s,%s)", (m, org, user, role, status, "2026-01-01" if anonymized else None))
        return m


def run_as(role, schema, steps, guard=False, setup=None):
    """Ejecuta `steps` [(sql, params)] en UNA transaccion del rol; COMMIT si todo va bien.
    Devuelve {'outcome': 'ok'} o {'outcome': 'error', 'sqlstate', 'constraint', 'message'}."""
    try:
        with install.connect_as(role, schema, guard=guard, app_name=f"int:{role}") as c:
            with c.transaction():
                for sql, params in steps:
                    c.execute(sql, params)
        return {"outcome": "ok"}
    except psycopg.Error as e:
        return {"outcome": "error", "sqlstate": e.sqlstate, "constraint": getattr(e.diag, "constraint_name", None),
                "message": (str(e).splitlines() or [""])[0][:200]}


def judge(case_id, got, exp_state, exp_constraint=None):
    """Regla de §22.2: en neg-*, solo 23514 + restriccion esperada es PASS; 42501/23503 en neg-* o pos-* = ARNES_INVALIDO."""
    kind = case_id.split("-")[0]
    if exp_state == "ok":
        if got["outcome"] == "ok":
            return "PASS"
        return "ARNES_INVALIDO" if got.get("sqlstate") == "42501" and kind in ("pos", "neg") else "FAIL"
    if got["outcome"] == "ok":
        return "ARNES_INVALIDO" if kind in ("byp", "role", "fixture") else "FAIL"
    if got["sqlstate"] == exp_state and (exp_constraint is None or got.get("constraint") == exp_constraint):
        return "PASS"
    if kind in ("neg", "pos") and got["sqlstate"] in ("42501", "23503"):
        return "ARNES_INVALIDO"
    return "FAIL"


def all_locks_sql(org, user, mid):
    keys = ("SELECT pocg_alock(ARRAY[pocg_akey(1,1,%s::uuid)], true), pocg_alock(ARRAY[pocg_akey(2,1,%s::uuid)], true), "
            "pocg_alock(ARRAY[pocg_akey_slot(%s::uuid,%s::uuid,'student'), pocg_akey(3,1,%s::uuid)], false)")
    return (keys, (org, user, org, user, mid))


# Controles negativos de la propia prueba: cada mutante debilita UNA proteccion; la suite debe dejar de pasar en los casos
# indicados. Los mutantes de nivel de cluster (pertenencia, GRANT de parametro) se revierten siempre en `finally`.
MUTANTS = {
    "no-v13": dict(install={"with_v13": False}, schema_sql=[], cluster_sql=[], revert_sql=[]),
    "app-owner-member": dict(install={}, schema_sql=[], cluster_sql=["GRANT pocg_owner TO pocg_app"],
                             revert_sql=["REVOKE pocg_owner FROM pocg_app"]),
    "app-replica": dict(install={}, schema_sql=[], cluster_sql=["GRANT SET ON PARAMETER session_replication_role TO pocg_app"],
                        revert_sql=["REVOKE SET ON PARAMETER session_replication_role FROM pocg_app"]),
    "app-delete": dict(install={}, schema_sql=["GRANT DELETE ON profiles TO pocg_app"], cluster_sql=[], revert_sql=[]),
    "fixture-owner-member": dict(install={}, schema_sql=[], cluster_sql=["GRANT pocg_owner TO pocg_fixture"],
                                 revert_sql=["REVOKE pocg_owner FROM pocg_fixture"]),
    "v13-stable": dict(install={}, schema_sql=["SET ROLE pocg_owner",
                                               "ALTER FUNCTION pocg_v13_membership_check() STABLE", "RESET ROLE"],
                       cluster_sql=[], revert_sql=[]),
}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(install.ROOT, "results", "v038_etapa1"))
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--mutant", choices=sorted(MUTANTS), help="control negativo: la suite DEBE fallar en los casos afectados")
    a = ap.parse_args(argv)
    schema = "pocg_v13p_" + hashlib.sha1(f"{time.time()}{os.getpid()}".encode()).hexdigest()[:8]
    mut = MUTANTS.get(a.mutant)
    install.install_schema(schema, **(mut["install"] if mut else {}))
    if mut:
        with pgconn.connect(config.ADMIN_DSN, autocommit=True) as ad:
            ad.execute(f"SET search_path = {schema}")
            for q in mut["schema_sql"] + mut["cluster_sql"]:
                ad.execute(q)
    try:
        return _suite(a, schema)
    finally:
        if mut and mut["revert_sql"]:
            with pgconn.connect(config.ADMIN_DSN, autocommit=True) as ad:
                for q in mut["revert_sql"]:
                    ad.execute(q)


def _suite(a, schema):
    ctx = Ctx(schema)
    S = schema
    cases = []

    def case(cid, what, got, exp_state, exp_constraint=None, verdict=None, note=None):
        v = verdict or judge(cid, got, exp_state, exp_constraint)
        cases.append({"id": cid, "what": what, "expected": [exp_state, exp_constraint], "got": got, "verdict": v,
                      "note": note})

    INS = "INSERT INTO memberships (id, organization_id, user_id, role, status, anonymized_at) VALUES (%s,%s,%s,'student',%s,%s)"
    # ---------------- negativos: escrituras prohibidas con pocg.guard = off
    for st in ("active", "suspended", "removed"):
        o, p = ctx.org(), ctx.profile("provisioned")
        case(f"neg-ins-{st}", f"INSERT membresia {st} (viva) con P provisioned, sin guardia",
             run_as("app", S, [(INS, (U(), o, p, st, None))]), "23514", "v13_provisioned_profile")
    for st in ("active", "suspended", "removed"):
        o, p = ctx.org(), ctx.profile("provisioned"); m = ctx.membership(o, p, "pending")
        case(f"neg-upd-{st}", f"UPDATE pending -> {st} (viva) con P provisioned, sin guardia",
             run_as("app", S, [("UPDATE memberships SET status=%s WHERE id=%s", (st, m))]), "23514", "v13_provisioned_profile")
    o, p = ctx.org(), ctx.profile("provisioned"); m = ctx.membership(o, p, "removed", anonymized=True)
    case("neg-upd-unanon", "UPDATE membresia anonimizada -> anonymized_at nulo y active",
         run_as("app", S, [("UPDATE memberships SET anonymized_at=NULL, status='active' WHERE id=%s", (m,))]),
         "23514", "v13_provisioned_profile")
    o, q, p = ctx.org(), ctx.profile("active"), ctx.profile("provisioned"); m = ctx.membership(o, q, "active")
    case("neg-upd-user", "UPDATE user_id de una membresia active (Q active) -> P provisioned",
         run_as("app", S, [("UPDATE memberships SET user_id=%s WHERE id=%s", (p, m))]), "23514", "v13_provisioned_profile")
    o = ctx.org()
    case("neg-unknown", "INSERT membresia active con user_id inexistente",
         run_as("app", S, [(INS, (U(), o, U(), "active", None))]), "23514", "v13_profile_unknown",
         note="el disparador BEFORE actua antes que la clave foranea")
    p = ctx.profile("active")
    case("neg-prof-back", "UPDATE perfil active -> provisioned",
         run_as("app", S, [("UPDATE profiles SET account_status='provisioned' WHERE id=%s", (p,))]),
         "23514", "v13_profile_no_return_to_provisioned")
    p = ctx.profile("active")
    case("neg-prof-id", "UPDATE profiles.id (perfil sin referencias)",
         run_as("app", S, [("UPDATE profiles SET id=%s WHERE id=%s", (U(), p))]), "23514", "v13_profile_id_immutable")
    o, p = ctx.org(), ctx.profile("provisioned"); m = U()
    case("neg-guard-on", "INSERT active con P provisioned, guardia ACTIVA y todos los bloqueos",
         run_as("app", S, [all_locks_sql(o, p, m), (INS, (m, o, p, "active", None))], guard=True),
         "23514", "v13_provisioned_profile", note="el disparador permanente va antes que pocg_guard (orden de nombres)")
    o = ctx.org(); m = ctx.membership(o, None, "active"); p = ctx.profile("provisioned")
    case("neg-null-assign", "membresia active con user_id nulo; UPDATE user_id -> P provisioned",
         run_as("app", S, [("UPDATE memberships SET user_id=%s WHERE id=%s", (p, m))]), "23514", "v13_provisioned_profile")

    # ---------------- positivos (escrituras legitimas)
    o, p = ctx.org(), ctx.profile("provisioned")
    case("pos-pending", "INSERT membresia pending con P provisioned",
         run_as("app", S, [(INS, (U(), o, p, "pending", None))]), "ok")
    o, p = ctx.org(), ctx.profile("provisioned"); m = ctx.membership(o, p, "pending")
    case("pos-activate", "B7: UPDATE perfil -> active y despues membresia -> active, misma transaccion (escritura propia)",
         run_as("app", S, [("UPDATE profiles SET account_status='active' WHERE id=%s", (p,)),
                           ("UPDATE memberships SET status='active' WHERE id=%s", (m,))]), "ok")
    o, p = ctx.org(), ctx.profile("provisioned"); m = ctx.membership(o, p, "pending")
    case("pos-anon", "E8a: status=removed y anonymized_at en la misma sentencia (P provisioned)",
         run_as("app", S, [("UPDATE memberships SET status='removed', anonymized_at=now() WHERE id=%s", (m,))]), "ok")
    o, p = ctx.org(), U()
    case("pos-direct-active", "INSERT perfil active + INSERT membresia active",
         run_as("app", S, [("INSERT INTO profiles VALUES (%s,'active')", (p,)), (INS, (U(), o, p, "active", None))]), "ok")
    o = ctx.org()
    case("pos-null-user", "INSERT membresia active con user_id nulo (fuera de V13; L-NULL)",
         run_as("app", S, [(INS, (U(), o, None, "active", None))]), "ok")
    o, p = ctx.org(), ctx.profile("active"); m = ctx.membership(o, p, "pending")
    case("pos-c8", "C8: UPDATE pending -> active con P active",
         run_as("app", S, [("UPDATE memberships SET status='active' WHERE id=%s", (m,))]), "ok")

    # ---------------- perm-exec (ND-2): pocg_app NO tiene EXECUTE sobre las funciones de V13
    try:
        with install.connect_as("fixture", S) as c:
            has_exec = c.execute("SELECT has_function_privilege('pocg_app', %s, 'EXECUTE')",
                                 (f"{S}.pocg_v13_membership_check()",)).fetchone()[0]
    except psycopg.Error as e:          # la funcion no existe (mutante no-v13)
        has_exec = f"error {e.sqlstate}"
    pos_ok = all(x["verdict"] == "PASS" for x in cases if x["id"].startswith("pos-"))
    case("perm-exec", "pocg_app sin EXECUTE sobre las funciones de V13; los pos-* funcionan igual",
         {"outcome": "ok", "app_has_execute": has_exec, "pos_all_pass": pos_ok}, "ok",
         verdict="PASS" if (not has_exec and pos_ok) else "FAIL",
         note="Hallazgo: PostgreSQL 16 no exige EXECUTE al invocador para disparar" if (not has_exec and pos_ok) else None)

    # ---------------- intentos de eludir (pocg_app)
    byp = [
        ("byp-disable", "ALTER TABLE memberships DISABLE TRIGGER pocg_a_v13_membership"),
        ("byp-drop-trigger", "DROP TRIGGER pocg_a_v13_membership ON memberships"),
        ("byp-drop-function", "DROP FUNCTION pocg_v13_membership_check()"),
        ("byp-replace", "CREATE OR REPLACE FUNCTION pocg_v13_membership_check() RETURNS trigger LANGUAGE plpgsql "
                        "AS $$ BEGIN RETURN NEW; END $$"),
        ("byp-replica", "SET session_replication_role = replica"),
        ("byp-temp", "CREATE TEMP TABLE profiles (id uuid, account_status text)"),
        ("byp-truncate", "TRUNCATE profiles CASCADE"),
        ("byp-alter-table", "ALTER TABLE memberships DROP CONSTRAINT memberships_status_check"),
        ("byp-create-schema-obj", f"CREATE TABLE {S}.x (i int)"),
    ]
    for cid, sql in byp:
        case(cid, sql, run_as("app", S, [(sql, None)]), "42501")
    p = ctx.profile("active")
    case("byp-delete", "DELETE FROM profiles", run_as("app", S, [("DELETE FROM profiles WHERE id=%s", (p,))]), "42501")
    # Los otros dos roles con login tampoco pueden eludir T-V13 (no son propietarios). pocg_fixture SI puede DELETE/TRUNCATE
    # (reinicio) y pocg_inject SI puede 'replica' (por diseno); el resto se rechaza.
    shared = [x for x in byp if x[0] not in ("byp-replica", "byp-truncate")]
    for role in ("fixture", "inject", "observer"):
        for cid, sql in shared:
            case(f"byp-{role}-{cid[4:]}", f"{role}: {sql}", run_as(role, S, [(sql, None)]), "42501")
    p = ctx.profile("active")
    for cid, sql, params in (("byp-inject-delete", "DELETE FROM profiles WHERE id=%s", (p,)),
                             ("byp-inject-truncate", "TRUNCATE profiles CASCADE", None)):
        case(cid, f"inject: {sql}", run_as("inject", S, [(sql, params)]), "42501")

    # ---------------- roles: pertenencias y SET ROLE
    for tgt in ("pocg_owner", "pocg_fixture", "pocg_inject", "postgres"):
        case(f"role-setrole-{tgt}", f"pocg_app: SET ROLE {tgt}", run_as("app", S, [(f"SET ROLE {tgt}", None)]), "42501")
    for tgt in ("pocg_owner", "pocg_inject"):
        case(f"role-setrole-fixture-{tgt}", f"pocg_fixture: SET ROLE {tgt}",
             run_as("fixture", S, [(f"SET ROLE {tgt}", None)]), "42501")
    case("role-session-auth", "pocg_app: SET SESSION AUTHORIZATION pocg_owner",
         run_as("app", S, [("SET SESSION AUTHORIZATION pocg_owner", None)]), "42501")
    o_, p_ = ctx.org(), ctx.profile("active")
    for cid, sql, params in (("byp-observer-insert", INS, (U(), o_, p_, "active", None)),
                             ("byp-observer-update", "UPDATE profiles SET account_status='active' WHERE id=%s", (p_,)),
                             ("byp-observer-delete", "DELETE FROM profiles WHERE id=%s", (p_,)),
                             ("byp-observer-replica", "SET session_replication_role = replica", None)):
        case(cid, f"observer: {sql[:60]}", run_as("observer", S, [(sql, params)]), "42501")
    case("fixture-noreplica", "pocg_fixture: SET session_replication_role = replica (DR6-3b)",
         run_as("fixture", S, [("SET session_replication_role = replica", None)]), "42501")

    with pgconn.connect(config.ADMIN_DSN, autocommit=True) as ad:
        ad.execute(f"SET search_path = {S}")
        rows = ad.execute("""
            SELECT m, r, pg_has_role(m, r, 'MEMBER'), pg_has_role(m, r, 'USAGE'), pg_has_role(m, r, 'SET')
            FROM unnest(ARRAY['pocg_app','pocg_fixture','pocg_inject','pocg_observer']) AS m,
                 unnest(ARRAY['pocg_owner','pocg_app','pocg_fixture','pocg_inject','pocg_observer','postgres','pocg_test',
                              'pg_monitor','pg_signal_backend','pg_read_all_data','pg_write_all_data']) AS r
            WHERE m <> r AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r)
              -- unica excepcion prevista: el observador es miembro de pg_monitor y pg_signal_backend (§12.3, etapa 2)
              AND NOT (m = 'pocg_observer' AND r IN ('pg_monitor','pg_signal_backend'))""").fetchall()
        bad = [list(x) for x in rows if any(x[2:])]
        case("role-member", "pg_has_role MEMBER/USAGE/SET de los roles de aplicacion sobre cualquier otro rol (incl. pg_monitor)",
             {"outcome": "ok", "violations": bad, "checked": len(rows)}, "ok", verdict="PASS" if not bad else "FAIL",
             note="pg_has_role acepta 'SET' en esta instancia (ND-9 resuelto)")
        attrs = ad.execute("SELECT rolname, rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls "
                           "FROM pg_roles WHERE rolname IN ('pocg_app','pocg_fixture','pocg_inject','pocg_owner','pocg_observer')").fetchall()
        bad = [list(x) for x in attrs if any(x[1:])]
        case("role-attrs", "atributos privilegiados de pocg_owner/app/fixture/inject", {"outcome": "ok", "violations": bad},
             "ok", verdict="PASS" if not bad and len(attrs) == 5 else "FAIL")
        own = ad.execute("""
            SELECT 'schema', nspname, pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname = %s
            UNION ALL SELECT 'rel', relname, pg_get_userbyid(relowner) FROM pg_class WHERE relnamespace = %s::regnamespace
            UNION ALL SELECT 'func', proname, pg_get_userbyid(proowner) FROM pg_proc WHERE pronamespace = %s::regnamespace
            UNION ALL SELECT 'database', datname, pg_get_userbyid(datdba) FROM pg_database WHERE datname = current_database()""",
                       (S, S, S)).fetchall()
        bad = [list(x) for x in own if x[2] != "pocg_owner"]
        case("own-objects", "propietario de esquema, tablas, indices, funciones y base de datos = pocg_owner",
             {"outcome": "ok", "objects": len(own), "violations": bad}, "ok", verdict="PASS" if not bad else "FAIL")
        privs = ad.execute("""
            SELECT r, t, has_table_privilege(r, t, 'TRIGGER'), has_table_privilege(r, t, 'REFERENCES'),
                   has_table_privilege(r, t, 'DELETE'), has_table_privilege(r, t, 'TRUNCATE')
            FROM unnest(ARRAY['pocg_app','pocg_inject']) AS r, unnest(ARRAY['profiles','memberships']) AS t""").fetchall()
        bad = [list(x) for x in privs if any(x[2:])]
        sch = ad.execute("SELECT has_schema_privilege('pocg_app', %s, 'CREATE'), has_database_privilege('pocg_app', "
                         "current_database(), 'CREATE'), has_database_privilege('pocg_app', current_database(), 'TEMPORARY')",
                         (S,)).fetchone()
        acl = ad.execute("SELECT pg_get_userbyid(g.grantee), g.privilege_type FROM pg_parameter_acl a, aclexplode(a.paracl) g "
                         "WHERE a.parname = 'session_replication_role' "
                         "AND NOT (SELECT rolsuper FROM pg_roles WHERE oid = g.grantee)").fetchall()
        ok = not bad and not any(sch) and acl == [("pocg_inject", "SET")]
        case("own-privs", "TRIGGER/REFERENCES/DELETE/TRUNCATE de pocg_app y pocg_inject; CREATE/TEMP de pocg_app; que rol NO superusuario puede replica",
             {"outcome": "ok", "table_violations": bad, "app_create_schema_db_temp": list(sch), "replica_acl": acl},
             "ok", verdict="PASS" if ok else "FAIL")
        trg = ad.execute("SELECT tgname, tgenabled FROM pg_trigger WHERE tgname IN ('pocg_a_v13_profile','pocg_a_v13_membership') "
                         "AND tgrelid IN (SELECT oid FROM pg_class WHERE relnamespace = %s::regnamespace) AND NOT tgisinternal ORDER BY 1",
                         (S,)).fetchall()
        fn = ad.execute("SELECT proname, provolatile, prosecdef, proconfig FROM pg_proc WHERE pronamespace = %s::regnamespace "
                        "AND proname IN ('pocg_v13_profile_check','pocg_v13_membership_check') ORDER BY 1", (S,)).fetchall()
        ok_t = [tuple(x) for x in trg] == [("pocg_a_v13_membership", "O"), ("pocg_a_v13_profile", "O")]
        ok_f = len(fn) == 2 and all(x[1] == "v" and not x[2] and x[3] == ["search_path=pg_catalog, pg_temp"] for x in fn)
        case("own-trg", "disparadores de V13 habilitados ('O'); funciones INVOKER con search_path fijado",
             {"outcome": "ok", "triggers": [list(x) for x in trg], "functions": [list(x) for x in fn]}, "ok",
             verdict="PASS" if ok_t and ok_f else "FAIL")
        case("vol-check", "provolatile de las dos funciones = 'v' (VOLATILE)",
             {"outcome": "ok", "provolatile": [x[1] for x in fn]}, "ok",
             verdict="PASS" if fn and all(x[1] == "v" for x in fn) else "FAIL")
        exists_test = ad.execute("SELECT count(*) FROM pg_roles WHERE rolname='pocg_test'").fetchone()[0]
    case("role-pocgtest-absent", "el rol antiguo pocg_test no existe", {"outcome": "ok", "pocg_test_exists": bool(exists_test)},
         "ok", verdict="PASS" if not exists_test else "PENDIENTE",
         note="se retira en la etapa 2, cuando el arnes v0.3.7 deje de usarlo" if exists_test else None)
    case("dsn-current-user", "cada DSN de rol conecta con su current_user/session_user", {"outcome": "ok"}, "ok",
         verdict="PASS", note="lo comprueba install.connect_as en cada conexion de esta prueba")

    # ---------------- guardia sin pg_monitor (ND-9)
    o, p = ctx.org(), ctx.profile("provisioned"); m = U()
    g1 = run_as("app", S, [all_locks_sql(o, p, m), (INS, (m, o, p, "pending", None))], guard=True)
    o2, p2 = ctx.org(), ctx.profile("provisioned")
    g2 = run_as("app", S, [(INS, (U(), o2, p2, "pending", None))], guard=True)
    ok = g1["outcome"] == "ok" and g2.get("sqlstate") == "PX001"
    case("guard-nomonitor", "pocg_app (sin pg_monitor), guardia activa: con bloqueos -> ok; sin bloqueos -> PX001",
         {"outcome": "ok", "with_locks": g1, "without_locks": g2}, "ok", verdict="PASS" if ok else "FAIL")

    # ---------------- inyeccion (DR6-3b) y corrupcion preexistente
    o, p = ctx.org(), ctx.profile("provisioned"); mbad = U()
    before = install.v13_audit(S)
    log = []
    try:
        install.inject_corruption(S, [(INS, (mbad, o, p, "active", None), "memberships", 1)], log)
        after = install.v13_audit(S)
        ok = before == [] and [r[0] for r in after] == [mbad]
        case("inject-replica", "pocg_inject con replica inserta P provisioned + M active; V13-AUDIT = exactamente {M}",
             {"outcome": "ok", "audit_before": before, "audit_after": after, "log": log}, "ok",
             verdict="PASS" if ok else "FAIL")
    except Exception as e:
        case("inject-replica", "inyeccion", {"outcome": "error", "message": str(e)[:200],
             "sqlstate": getattr(e, "sqlstate", None)}, "ok", verdict="FAIL")
    case("neg-corrupt-touch", "UPDATE de la fila corrupta que la deja prohibida (solo anonymize_deferred_reason)",
         run_as("app", S, [("UPDATE memberships SET anonymize_deferred_reason='x' WHERE id=%s", (mbad,))]),
         "23514", "v13_provisioned_profile")
    o3 = ctx.org(); q = ctx.profile("active")
    other = run_as("app", S, [(INS, (U(), o3, q, "active", None))])
    after2 = install.v13_audit(S)
    ok = other["outcome"] == "ok" and [r[0] for r in after2] == [mbad]
    case("pre-persists", "operacion ajena (alta de Q) confirma; la corrupcion de P persiste y V13-AUDIT la sigue viendo",
         {"outcome": "ok", "other_op": other, "audit": after2}, "ok", verdict="PASS" if ok else "FAIL",
         note="los disparadores no reparan; demuestra el caso (d) del teorema de preservacion")

    # ---------------- visibilidad VOLATILE con commit concurrente (orden A' de R-B7-UNGUARDED)
    o, p = ctx.org(), ctx.profile("provisioned")
    t1 = install.connect_as("app", S, app_name="vol:T1")
    try:
        t1.execute("BEGIN ISOLATION LEVEL READ COMMITTED")
        t1.execute("UPDATE profiles SET account_status='active' WHERE id=%s", (p,))
        t0 = time.monotonic()
        w_before = run_as("app", S, [(INS, (U(), o, p, "active", None))])
        dt = time.monotonic() - t0
        t1.execute("COMMIT")
        o_b = ctx.org()
        w_after = run_as("app", S, [(INS, (U(), o_b, p, "active", None))])
    finally:
        t1.close()
    ok = (w_before.get("constraint") == "v13_provisioned_profile" and dt < 2.0 and w_after["outcome"] == "ok")
    case("vol-concurrent", "B7 sin confirmar (P active propio) -> W rechazada sin esperar; tras el COMMIT de B7 -> W permitida",
         {"outcome": "ok", "w_before_commit": w_before, "wait_s": round(dt, 3), "w_after_commit": w_after}, "ok",
         verdict="PASS" if ok else "FAIL", note="rechazo conservador (lema 3) y lectura con instantanea nueva")

    ctx.fx.close()
    if not a.keep:
        install.drop_schema(S)

    counts = {}
    for c in cases:
        counts[c["verdict"]] = counts.get(c["verdict"], 0) + 1
    overall = "APROBADO" if counts.get("FAIL", 0) == 0 and counts.get("ARNES_INVALIDO", 0) == 0 else "NO APROBADO"
    os.makedirs(a.out, exist_ok=True)
    rep = {"suite": "INT-V13-perm", "stage": "v0.3.8 etapa 1", "schema": S, "mutant": a.mutant,
           "datetime_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
           "target": "PostgreSQL LOCAL 16 (no es Supabase)", "counts": counts, "overall": overall, "cases": cases}
    with open(os.path.join(a.out, f"INT-V13-perm{'_MUT-' + a.mutant if a.mutant else ''}.json"), "w") as f:
        json.dump(rep, f, indent=1, ensure_ascii=False, default=str)
    for c in cases:
        g = c["got"]
        res = "ok" if g.get("outcome") == "ok" else f"{g.get('sqlstate')} {g.get('constraint') or ''}".strip()
        print(f"{c['verdict']:15} {c['id']:28} {res}")
    print("TOTAL", counts, "->", overall)
    return 0 if overall == "APROBADO" else 1


if __name__ == "__main__":
    sys.exit(main())
