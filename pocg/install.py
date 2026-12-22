"""v0.3.8: instalacion de un esquema con roles separados (docs/DISENO_v038.md §12.3) e inyeccion explicita de corrupcion
(§12.3.3, DR6-3b). Etapa 1: lo usan INT-V13-perm y, mas adelante, el arnes migrado."""
import json, os, time
import psycopg
from . import pgconn
from . import config

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SQL_ORDER = ["schema.sql", "v13_permanent.sql", "v14_permanent.sql", "guard_advisory.sql"]   # etapa 3: X1; etapa 4c: T-V14


def _sql(name):
    with open(os.path.join(ROOT, "sql", name)) as f:
        return f.read()


def install_schema(schema, with_guard=True, with_v13=True):
    """El superusuario crea el esquema con propietario pocg_owner; todo lo demas se instala con SET ROLE pocg_owner,
    asi que el propietario de tablas, funciones y disparadores es pocg_owner (nunca un rol con login).
    Etapa 3: estados X1 en schema.sql y T-V13 instalado por defecto (with_v13=False solo para controles negativos)."""
    with pgconn.connect(config.ADMIN_DSN, autocommit=True) as a:
        a.execute(f"CREATE SCHEMA {schema} AUTHORIZATION pocg_owner")
        with a.transaction():
            a.execute("SET LOCAL ROLE pocg_owner")
            a.execute(f"SET LOCAL search_path = {schema}")
            for name in SQL_ORDER:
                if name == "guard_advisory.sql" and not with_guard:
                    continue
                if name in ("v13_permanent.sql", "v14_permanent.sql") and not with_v13:   # 4c: V14 va con V13
                    continue
                a.execute(_sql(name))
            a.execute(_sql("grants_v038.sql").replace("{schema}", schema))


def drop_schema(schema):
    with pgconn.connect(config.ADMIN_DSN, autocommit=True) as a:
        a.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")


def connect_as(role, schema, guard=False, app_name=None):
    """Conexion de un rol de aplicacion. Comprueba current_user y session_user (dsn-current-user, §12.3.1)."""
    opts = f"-c search_path={schema} -c default_transaction_isolation=read\\ committed"
    if guard:
        opts += " -c pocg.guard=on"
    if config.TARGET == "supabase":            # S2: un solo usuario de conexion; el rol se toma con SET ROLE
        opts += f" -c role={config.ROLE_NAME[role]}"
    c = pgconn.connect(config.ROLE_DSN[role], autocommit=True, options=opts, application_name=app_name or role)
    cu, su = c.execute("SELECT current_user, session_user").fetchone()
    # S2 (Supabase): un unico usuario de conexion (pocg_ci) con SET ROLE -> session_user es pocg_ci (desviacion documentada).
    su_expected = config.SUPA_LOGIN if config.TARGET == "supabase" else config.ROLE_NAME[role]
    if cu != config.ROLE_NAME[role] or su != su_expected:
        c.close()
        raise RuntimeError(f"ARNES INVALIDO: conexion '{role}' con current_user={cu}, session_user={su}")
    return c


def inject_corruption(schema, statements, log=None):
    """Inyeccion explicita (DR6-3b): conexion dedicada de pocg_inject, abierta y cerrada en cada llamada;
    transaccional (SET LOCAL replica); registrada; comprobada antes del COMMIT (solo las filas previstas).
    statements: lista de (sql, params, tabla, n_filas_esperadas)."""
    if config.TARGET == "supabase":
        return _inject_supabase(schema, statements, log)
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


def _inject_supabase(schema, statements, log=None):
    """S2 (Supabase): sin superusuario no existe session_replication_role = replica (S1, caso P-9). Alternativa probada en S1
    (casos I-1, I-3): el PROPIETARIO (pocg_owner) desactiva los disparadores de usuario (T-V13, T-V14 y la guardia) solo de las
    tablas tocadas, dentro de UNA transaccion, inyecta y los reactiva antes del COMMIT. Diferencias con replica: las claves
    foraneas SI se comprueban (disparadores internos activos) y ALTER TABLE toma AccessExclusive (solo vale con el sistema en
    reposo, como en todos los usos del arnes). Mismas comprobaciones de filas que la via local."""
    rec = {"injected_with_replica": False, "injected_with": "owner_disable_trigger_user", "role": "pocg_owner",
           "t": time.time(), "rows": []}
    tables = []
    for _, _, table, _ in statements:
        if table not in tables:
            tables.append(table)
    opts = f"-c search_path={schema} -c default_transaction_isolation=read\\ committed -c role=pocg_owner"
    with pgconn.connect(config.ADMIN_DSN, autocommit=True, options=opts, application_name="inject") as c:
        if c.execute("SELECT current_user").fetchone()[0] != "pocg_owner":
            raise RuntimeError("ARNES INVALIDO: inyeccion Supabase sin pocg_owner")
        with c.transaction():
            # El pooler reutiliza backends: pg_stat_xact_* puede traer contadores aun no volcados de otro cliente del mismo
            # backend (visto en el smoke s2 v1). Se toma una linea base al empezar y se compara el incremento.
            base = {r[0]: r[1] + r[2] for r in c.execute(
                "SELECT relname, n_tup_ins, n_tup_upd FROM pg_stat_xact_user_tables WHERE schemaname = %s", (schema,))}
            for t in tables:
                c.execute(f'ALTER TABLE "{t}" DISABLE TRIGGER USER')
            expected = {}
            for sql, params, table, n in statements:
                cur = c.execute(sql, params)
                if cur.rowcount != n:
                    raise RuntimeError(f"ARNES INVALIDO: inyeccion en {table} escribio {cur.rowcount} filas, se esperaban {n}")
                expected[table] = expected.get(table, 0) + n
                rec["rows"].append({"table": table, "sql": sql, "params": [str(p) for p in params]})
            seen = {r[0]: r[1] + r[2] - base.get(r[0], 0) for r in c.execute(
                "SELECT relname, n_tup_ins, n_tup_upd FROM pg_stat_xact_user_tables WHERE schemaname = %s", (schema,))}
            seen = {k: v for k, v in seen.items() if v > 0}
            for t in tables:
                c.execute(f'ALTER TABLE "{t}" ENABLE TRIGGER USER')
            if seen != expected:
                raise RuntimeError(f"ARNES INVALIDO: la inyeccion toco {seen}, se esperaba {expected}")
        off = c.execute("SELECT count(*) FROM pg_trigger t JOIN pg_class r ON r.oid = t.tgrelid JOIN pg_namespace n ON n.oid = r.relnamespace "
                        "WHERE n.nspname = %s AND NOT t.tgisinternal AND t.tgenabled = 'D'", (schema,)).fetchone()[0]
        if off:
            raise RuntimeError(f"ARNES INVALIDO: {off} disparadores desactivados tras la inyeccion")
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
