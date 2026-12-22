"""S2: punto unico de conexion. En local (POCG_TARGET=local) es psycopg.connect sin cambios.
En Supabase (POCG_TARGET=supabase), el pooler Supavisor IGNORA las opciones de arranque (options="-c ..."), y el pid que
ve el cliente no es el del backend. Por eso aqui:
  - se conecta sin `options` y despues se aplica cada `-c nombre=valor` con SET (role -> SET ROLE, el resto set_config);
  - application_name tambien se fija con set_config;
  - backend_pid(conn) devuelve pg_backend_pid() del servidor (en local, conn.info.backend_pid).
Comprobado en S2 paso 0 (evidence/v038_supabase_s2/paso0_conexion)."""
import re
import psycopg
from . import config

_OPT = re.compile(r"-c\s+([A-Za-z0-9_.]+)=((?:\\\s|\S)+)")


def parse_options(opts):
    return [(k, v.replace("\\ ", " ")) for k, v in _OPT.findall(opts or "")]


def connect(dsn=None, **kw):
    if config.TARGET != "supabase":
        return psycopg.connect(dsn, **kw)
    opts = kw.pop("options", None)
    app = kw.pop("application_name", None)
    c = psycopg.connect(dsn, **kw)
    try:
        # El pooler puede reutilizar un backend de otro cliente: limpiar rol, parametros y bloqueos de sesion heredados.
        ac = c.autocommit
        c.autocommit = True
        c.execute("DISCARD ALL")
        c.autocommit = ac
        if app:
            c.execute("SELECT set_config('application_name', %s, false)", (app,))
        pairs = parse_options(opts)
        for k, v in pairs:                       # el rol primero: set_config de parametros ya como ese rol
            if k == "role":
                c.execute(f'SET ROLE "{v}"')
        for k, v in pairs:
            if k != "role":
                c.execute("SELECT set_config(%s, %s, false)", (k, v))
        if not kw.get("autocommit"):
            c.commit()
        c._pocg_pid = c.execute("SELECT pg_backend_pid()").fetchone()[0]
        if not kw.get("autocommit"):
            c.commit()
    except Exception:
        c.close()
        raise
    return c


def backend_pid(c):
    if config.TARGET != "supabase":
        return c.info.backend_pid
    p = getattr(c, "_pocg_pid", None)
    if p is None:
        p = c.execute("SELECT pg_backend_pid()").fetchone()[0]
        try: c._pocg_pid = p
        except Exception: pass
    return p
