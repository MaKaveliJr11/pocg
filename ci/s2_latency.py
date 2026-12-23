"""S2: mide la latencia de ida y vuelta al pooler antes de empezar un trozo. Imprime 'p50_ms ubicacion'.
La latencia depende de en que region de Azure cae el runner de GitHub (Virginia ~7 ms; Iowa ~33; Arizona ~52)."""
import json, time, urllib.request
from pocg import pgconn, config
with pgconn.connect(config.ADMIN_DSN, autocommit=True) as c:
    ts = []
    for _ in range(100):
        t0 = time.perf_counter(); c.execute("select 1").fetchone(); ts.append(time.perf_counter() - t0)
ts.sort()
try:
    j = json.loads(urllib.request.urlopen("https://ipinfo.io/json", timeout=10).read().decode())
    loc = f"{j.get('city')},{j.get('region')}".replace(" ", "_")
except Exception:
    loc = "desconocida"
print(f"{ts[50]*1000:.2f} {loc}")
