"""v0.3.8: instalacion de un esquema con roles separados (docs/DISENO_v038.md §12.3) e inyeccion explicita de corrupcion
(§12.3.3, DR6-3b). Etapa 1: lo usan INT-V13-perm y, mas adelante, el arnes migrado."""
import json, os, time
import psycopg
from . import config

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SQL_ORDER = ["schema.sql", "v038_states.sql", "v13_permanent.sql", "guard_advisory.sql"]


def _sql(name):
    with open(os.path.join(ROOT, "sql", name)) as f:
        return f.read()


def install_schema(schema, with_guard=True, with_v13=True, with_v038_states=True):
    """El superusuario crea el esquema con propietario pocg_owner; todo lo demas se instala con SET ROLE pocg_owner,
    asi que el propietario de tablas, funciones y disparadores es pocg_owner (nunca un rol con login).
    Etapa 2: el arnes v0.3.7 instala con with_v038_states=False y with_v13=False (estados y semantica de v0.3.7, sin cambios
    de comportamiento); los estados X1 y T-V13 entran en el arnes en la etapa 3, junto con las operaciones nuevas."""
    with psycopg.connect(config.ADMIN_DSN, autocommit=True) as a:
        a.execute(f"CREATE SCHEMA {schema} AUTHORIZATION pocg_owner")
        with a.transaction():
            a.execute("SET LOCAL ROLE pocg_owner")
            a.execute(f"SET LOCAL search_path = {schema}")
            for name in SQL_ORDER:
                if name == "guard_advisory.sql" and not with_guard:
                    continue
                if name == "v13_permanent.sql" and not with_v13:
                    continue
                if name == "v038_states.sql" and not with_v038_states:
                    continue
                a.execute(_sql(name))
            a.execute(_sql("grants_v038.sql").replace("{schema}", schema))


def drop_schema(schema):
    with psycopg.connect(config.ADMIN_DSN, autocommit=True) as a:
        a.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")


def connect_as(role, schema, guard=False, app_name=None):
    """Conexion de un rol de aplicacion. Comprueba current_user y session_user (dsn-current-user, §12.3.1)."""
    opts = f"-c search_path={schema} -c default_transaction_isolation=read\\ committed"
    if guard:
        opts += " -c pocg.guard=on"
    c = psycopg.connect(config.ROLE_DSN[role], autocommit=True, options=opts, application_name=app_name or role)
    cu, su = c.execute("SELECT current_user, session_user").fetchone()
    if cu != config.ROLE_NAME[role] or su != config.ROLE_NAME[role]:
        c.close()
        raise RuntimeError(f"ARNES INVALIDO: conexion '{role}' con current_user={cu}, session_user={su}")
    return c


def inject_corruption(schema, statements, log=None):
    """Inyeccion explicita (DR6-3b): conexion dedicada de pocg_inject, abierta y cerrada en cada llamada;
    transaccional (SET LOCAL replica); registrada; comprobada antes del COMMIT (solo las filas previstas).
    statements: lista de (sql, params, tabla, n_filas_esperadas)."""
    rec = {"injected_with_replica": True, "role": "pocg_inject", "t": time.time(), "rows": []}
    with connect_as("inject", schema, app_name="inject") as c:
        with c.transaction():
            c.execute("SET LOCAL session_replication_role = replica")
            expected = {}
            for sql, params, table, n in statements:
                cur = c.execute(sql, params)
                if cur.rowcount != n:
                    raise RuntimeError(f"ARNES INVALIDO: inyeccion en {table} escribio {cur.rowcount} filas, se esperaban {n}")
                expected[table] = expected.get(table, 0) + n
                rec["rows"].append({"table": table, "sql": sql, "params": [str(p) for p in params]})
            seen = {r[0]: r[1] + r[2] for r in c.execute(
                "SELECT relname, n_tup_ins, n_tup_upd FROM pg_stat_xact_user_tables WHERE schemaname = %s", (schema,))
                if r[1] + r[2] > 0}
            if seen != expected:
                raise RuntimeError(f"ARNES INVALIDO: la inyeccion toco {seen}, se esperaba {expected}")
    with connect_as("fixture", schema, app_name="inject-check") as c:
        if c.execute("SHOW session_replication_role").fetchone()[0] != "origin":
            raise RuntimeError("ARNES INVALIDO: replica activo fuera de la inyeccion")
    if log is not None:
        log.append(rec)
    return rec


V13_AUDIT_SQL = """
SELECT m.id::text, m.user_id::text, m.status, p.account_status
FROM memberships AS m LEFT JOIN profiles AS p ON p.id = m.user_id
WHERE m.user_id IS NOT NULL AND m.anonymized_at IS NULL AND m.status <> 'pending'
  AND (p.id IS NULL OR p.account_status <> 'active')
ORDER BY 1"""


def v13_audit(schema):
    """V13-AUDIT (§16): pares que violan V13 en el estado confirmado visible. Una sola instantanea."""
    with connect_as("fixture", schema, app_name="v13-audit") as c:
        with c.transaction():
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            return [tuple(r) for r in c.execute(V13_AUDIT_SQL).fetchall()]
