"""Coste de bloquear muchas clases (E8a con 1, 10, 50 y 200 inscripciones) y degradacion de F1 por E8a (C.8).
Solo se REGISTRAN tiempos (sin umbral hasta fijarlo [PENDIENTE])."""
import threading, time, traceback
from . import config, db, fixtures as F
from .harness import wait_stats, PASS, INCONCLUSIVE
from .ops import E8a, F1


def lock_cost(run_, reps, writer):
    out = []
    s = db.Session(run_.schema, "T1", 60000)
    fx = db.connect(run_.schema, "cost-fx", 60000, role="fixture")
    try:
        for n in (1, 10, 50, 200):
            durs, res = [], []
            for r in range(reps):
                with fx.transaction():
                    x = F.base(fx)
                    ks = [F.U() for _ in range(n)]
                    with fx.cursor() as cur:
                        cur.executemany("INSERT INTO classes (id, organization_id, teacher_membership_id, status) VALUES (%s,%s,%s,'archived')",
                                        [(k, x.org, x.PM) for k in ks])
                        cur.executemany("INSERT INTO class_enrollments (id, class_id, student_membership_id, status) VALUES (%s,%s,%s,'active')",
                                        [(F.U(), k, x.S1) for k in ks])
                op = E8a(member=x.S1, label_steps=False)
                t = time.monotonic(); o = s.submit(op.run_all).result(120); durs.append(time.monotonic() - t); res.append(o["result"])
            rec = dict(kind="cost", scenario="COST-E8a-lock-classes", order=f"n={n}", enrollments=n, reps=reps,
                       wait_s=wait_stats(durs), results={r: res.count(r) for r in set(res)}, status="REGISTRADO",
                       threshold="[PENDIENTE] sin umbral hasta fijarlo")
            writer.write(rec); out.append(rec)
    finally:
        s.close(); fx.close()
    return out


def f1_degradation(run_, reps, writer):
    fx = db.connect(run_.schema, "cost-fx", 60000, role="fixture")
    sF = db.Session(run_.schema, "T2", 60000); sE = db.connect(run_.schema, "cost-e8a", 60000, role="app")
    out = []
    try:
        with fx.transaction():
            x = F.base(fx); E = F.add_enrollment(fx, x, x.S1, x.K1, "active")
        def f1():
            op = F1(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=E, label_steps=False)
            t = time.monotonic(); o = sF.submit(op.run_all).result(120); return time.monotonic() - t, o["result"]
        alone = [f1()[0] for _ in range(reps)]
        stop = threading.Event(); cnt = [0]
        def bg():
            while not stop.is_set():
                E8a(member=x.S1, label_steps=False).run_all(sE); cnt[0] += 1
        th = threading.Thread(target=bg, daemon=True); th.start()
        with_e8a = [f1()[0] for _ in range(reps)]
        stop.set(); th.join(30)
        for name, d in (("sin_E8a", alone), ("con_E8a_concurrente", with_e8a)):
            rec = dict(kind="cost", scenario="COST-F1-latency", order=name, reps=reps, wait_s=wait_stats(d),
                       e8a_attempts_during=cnt[0] if name != "sin_E8a" else 0, status="REGISTRADO",
                       threshold="[PENDIENTE] sin umbral hasta fijarlo")
            writer.write(rec); out.append(rec)
    finally:
        fx.close(); sF.close(); sE.close()
    return out
