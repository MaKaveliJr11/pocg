"""S2 / paso 0: comprobacion de conexion desde GitHub Actions hacia Supabase (pooler de sesion, IPv4).
No ejecuta la bateria. Nunca imprime la contrasena. Escribe un JSON con lo observado; los fallos se registran, no se ocultan."""
import json, os, sys, time, threading
import psycopg

REF = os.environ["POCG_PROJECT_REF"]
PW = os.environ["POCG_DB_PASSWORD"]
HOSTS = [h for h in os.environ.get("POCG_POOLER_HOSTS", "aws-2-us-east-1.pooler.supabase.com").split(",") if h]
OUT = sys.argv[1] if len(sys.argv) > 1 else "s2_conn_check.json"
res = {"t_inicio": time.time(), "ref": REF, "intentos_host": [], "checks": {}, "errores": []}

def dsn(host):
    return f"host={host} port=5432 dbname=postgres user=pocg_ci.{REF} sslmode=require connect_timeout=15"

def conn(host, role=None, schema="pocg_s1", app="s2-check"):
    # Supavisor (modo sesion) ignora las opciones de arranque (-c ...): rol y search_path se fijan con SET tras conectar.
    c = psycopg.connect(dsn(host), password=PW, autocommit=True, application_name=app)
    if role:
        c.execute(f"SET ROLE {role}")
    c.execute(f"SET search_path = {schema}")
    return c

host = None
for h in HOSTS:
    try:
        with conn(h) as c:
            v = c.execute("select version(), current_user, session_user, inet_server_addr()::text").fetchone()
        res["intentos_host"].append({"host": h, "ok": True, "version": v[0], "current_user": v[1], "session_user": v[2]})
        host = h; break
    except Exception as e:
        res["intentos_host"].append({"host": h, "ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}"})
res["host"] = host

def check(name):
    def deco(fn):
        try:
            res["checks"][name] = {"ok": True, **(fn() or {})}
        except Exception as e:
            res["checks"][name] = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:400]}"}
        return fn
    return deco

if host:
    @check("roles")
    def _():
        out = {}
        for r in ["pocg_app", "pocg_fixture", "pocg_inject", "pocg_observer", "pocg_owner"]:
            with conn(host, r) as c:
                cu, su = c.execute("select current_user, session_user").fetchone()
                out[r] = {"current_user": cu, "session_user": su, "ok": cu == r}
        if not all(v["ok"] for v in out.values()):
            raise RuntimeError(f"rol incorrecto: {out}")
        return {"detalle": out}

    @check("aviso_exclusion_y_guardia")
    def _():
        k = 0x2200000000000001
        a = conn(host, "pocg_app"); b = conn(host, "pocg_app")
        try:
            a.execute("begin"); a.execute("select pg_advisory_xact_lock(%s)", (k,))
            vis = a.execute("select pocg_has_key(%s, true)", (k,)).fetchone()[0]      # pg_locks por pid real del backend
            b_try1 = b.execute("select pg_try_advisory_xact_lock(%s)", (k,)).fetchone()[0]
            a.execute("commit")
            b.execute("begin"); b_try2 = b.execute("select pg_try_advisory_xact_lock(%s)", (k,)).fetchone()[0]; b.execute("commit")
            pa = a.execute("select pg_backend_pid()").fetchone()[0]; pb = b.execute("select pg_backend_pid()").fetchone()[0]
        finally:
            a.close(); b.close()
        if not (vis and b_try1 is False and b_try2 is True):
            raise RuntimeError(f"vis={vis} b_try1={b_try1} b_try2={b_try2}")
        return {"pocg_has_key_ve_su_bloqueo": vis, "b_mientras_a_tiene": b_try1, "b_tras_commit": b_try2, "pids_distintos": pa != pb}

    @check("observador_ve_bloqueo_y_termina")
    def _():
        k = 0x2200000000000002
        a = conn(host, "pocg_app", app="s2-holder"); b = conn(host, "pocg_app", app="s2-waiter"); o = conn(host, "pocg_observer")
        try:
            a.execute("begin"); a.execute("select pg_advisory_xact_lock(%s)", (k,))
            pa = a.execute("select pg_backend_pid()").fetchone()[0]; pb = b.execute("select pg_backend_pid()").fetchone()[0]
            res["pid_cliente_vs_servidor"] = {"cliente_a": a.info.backend_pid, "servidor_a": pa, "cliente_b": b.info.backend_pid, "servidor_b": pb}
            err = {}
            def wait():
                try:
                    b.execute("begin"); b.execute("select pg_advisory_xact_lock(%s)", (k,)); b.execute("commit")
                except Exception as e:
                    err["b"] = f"{type(e).__name__}: {str(e)[:200]}"
            t = threading.Thread(target=wait); t.start()
            seen = None; t0 = time.monotonic()
            while time.monotonic() - t0 < 10:
                r = o.execute("select wait_event_type, pg_blocking_pids(pid) from pg_stat_activity where pid=%s", (pb,)).fetchone()
                if r and r[0] == "Lock" and pa in r[1]:
                    seen = time.monotonic() - t0; break
                time.sleep(0.005)
            term = o.execute("select pg_terminate_backend(%s)", (pb,)).fetchone()[0]
            t.join(15)
            a.execute("commit")
        finally:
            for c in (a, b, o):
                try: c.close()
                except Exception: pass
        if seen is None or not term:
            raise RuntimeError(f"visto={seen} terminado={term} err={err}")
        return {"segundos_hasta_ver_bloqueo": round(seen, 4), "terminado": term, "error_en_waiter": err.get("b", "")}

    @check("latencia_ida_vuelta")
    def _():
        with conn(host, "pocg_app") as c:
            ts = []
            for _ in range(200):
                t0 = time.perf_counter(); c.execute("select 1").fetchone(); ts.append(time.perf_counter() - t0)
        ts.sort()
        return {"ms_p50": round(ts[100] * 1000, 2), "ms_p95": round(ts[190] * 1000, 2), "ms_max": round(ts[-1] * 1000, 2)}

    @check("conexiones_simultaneas")
    def _():
        cs = []; fallo = ""
        try:
            for i in range(150):
                try:
                    c = conn(host, "pocg_app", app=f"s2-n{i}"); c.execute("select 1"); cs.append(c)
                except Exception as e:
                    fallo = f"{type(e).__name__}: {str(e)[:300]}"; break
            n = len(cs)
        finally:
            for c in cs:
                try: c.close()
                except Exception: pass
        return {"maximo_abiertas": n, "limite_probado": 150, "error_al_pasar": fallo}

    @check("reutilizacion_de_backend")
    def _():
        # Deja un rol y parametros de sesion "sucios", cierra, y mira si conexiones nuevas los heredan.
        d = psycopg.connect(dsn(host), password=PW, autocommit=True)
        dpid = d.execute("select pg_backend_pid()").fetchone()[0]
        d.execute("SET ROLE pocg_app"); d.execute("select set_config('pocg.guard','on',false)"); d.execute("SET lock_timeout = 1234")
        d.close()
        obs = []
        for i in range(20):
            with psycopg.connect(dsn(host), password=PW, autocommit=True) as c:
                r = c.execute("select pg_backend_pid(), current_user, coalesce(current_setting('pocg.guard', true),''), current_setting('lock_timeout')").fetchone()
                obs.append({"pid": r[0], "current_user": r[1], "guard": r[2], "lock_timeout": r[3]})
        same = [o for o in obs if o["pid"] == dpid]
        leaked = [o for o in obs if o["current_user"] != "pocg_ci" or o["guard"] == "on" or o["lock_timeout"] == "1234ms"]
        return {"pid_sucio": dpid, "reusos_del_mismo_backend": len(same), "herencias_detectadas": len(leaked), "muestra": obs[:5], "fugas": leaked[:5]}

    @check("pgbench_disponible")
    def _():
        import shutil, subprocess
        p = shutil.which("pgbench")
        v = subprocess.run([p, "--version"], capture_output=True, text=True).stdout.strip() if p else ""
        return {"ruta": p or "", "version": v}

try:
    import urllib.request
    j = json.loads(urllib.request.urlopen("https://ipinfo.io/json", timeout=10).read().decode())
    res["runner_ubicacion"] = {k: j.get(k) for k in ("city", "region", "country", "org")}
except Exception as e:
    res["runner_ubicacion"] = {"error": str(e)[:100]}
res["t_fin"] = time.time()
res["todo_ok"] = bool(host) and all(v["ok"] for v in res["checks"].values())
json.dump(res, open(OUT, "w"), indent=1, ensure_ascii=False)
print(json.dumps({k: (v if k != "checks" else {n: c["ok"] for n, c in v.items()}) for k, v in res.items() if k != "intentos_host"}, indent=1))
