"""INT-19: inyeccion de corrupciones. 20 conjuntos de datos validos (0 hallazgos) + 5 corrupciones manuales (deben detectarse).
(a) estudiante anonimizado con inscripcion active -> V1;  (b) con inscripcion pending -> V1;
(c) profesor anonimizado con clase active -> V2;  (d) estudiante anonimizado con turno reserved -> V3;
(e) membresia anonimizada con estado distinto de removed -> V4.
Adicionalmente: V6 se valida en un esquema auxiliar sin la UNIQUE (porque con ella no se pueden inyectar duplicados),
y V5 (check_v5) se valida con estados falsificados."""
import random, traceback
import psycopg
from . import config, db, fixtures as F, verify
from .harness import PASS, FAIL, INCONCLUSIVE, ROOT
from .ops import E8a
import os


def _build_valid(rig, rng):
    """Construye un conjunto VALIDO ejecutando operaciones reales (E8a) sobre estados elegidos al azar."""
    c = rig.fx
    with c.transaction():
        x = F.base(c)
        for s in (x.S1, x.S2, x.S3):
            k = rng.choice(["none", "active_k1", "pending_k1", "active_k2", "turn_reserved", "turn_done"])
            if k == "active_k1": F.add_enrollment(c, x, s, x.K1, "active")
            elif k == "pending_k1": F.add_enrollment(c, x, s, x.K1, "pending")
            elif k == "active_k2": F.add_enrollment(c, x, s, x.K2, "active")
            elif k in ("turn_reserved", "turn_done"):
                F.add_enrollment(c, x, s, x.K2, "active")
                cv = F.add_conversation(c, x, s)
                F.add_turn(c, cv, "reserved" if k == "turn_reserved" else "committed")
        if rng.random() < 0.5:
            c.execute("UPDATE classes SET status='archived' WHERE id=%s", (x.K3,))
    out = {}
    for m in rng.sample([x.S1, x.S2, x.S3, x.P1, x.PM], k=rng.randint(2, 5)):
        op = E8a(member=m, label_steps=False)
        op.run_all(rig.s1.conn)
        out[str(m)] = op.result
    return x, out


def run(rig, run_, seed, n_valid, writer):
    rng = random.Random(f"{seed}:int19")
    results = []
    # ---- 20 conjuntos validos
    for i in range(n_valid):
        rec = dict(kind="int19", scenario="INT-19-valid", order="-", iteration=i, status=PASS, failures=[], inconclusive=[], sqlstates=[])
        try:
            x, ops = _build_valid(rig, rng)
            v = verify.run_v(rig.fx, org=x.org)
            rec["v"] = verify.v_summary(v); rec["e8a_results"] = ops
            if not verify.v_clean(v):
                rec["failures"].append(f"false_positive:conjunto valido con hallazgos {rec['v']}")
            # el resultado de cada E8a debe pasar V5
            for m, r in ops.items():
                for e in verify.check_v5(r, rig.fx, m):
                    rec["failures"].append("false_positive:" + e)
        except Exception as e:
            rec["inconclusive"].append(f"{type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-800:]
        rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
        writer.write(rec); results.append(rec)
    # ---- 5 corrupciones
    def corrupt(letter):
        c = rig.fx
        with c.transaction():
            x = F.base(c)
            if letter == "a":
                c.execute("UPDATE memberships SET anonymized_at=now(), status='removed' WHERE id=%s", (x.S1,))
                F.add_enrollment(c, x, x.S1, x.K1, "active"); return x, "V1"
            if letter == "b":
                c.execute("UPDATE memberships SET anonymized_at=now(), status='removed' WHERE id=%s", (x.S1,))
                F.add_enrollment(c, x, x.S1, x.K1, "pending"); return x, "V1"
            if letter == "c":
                c.execute("UPDATE memberships SET anonymized_at=now(), status='removed' WHERE id=%s", (x.P1,)); return x, "V2"
            if letter == "d":
                c.execute("UPDATE memberships SET anonymized_at=now(), status='removed' WHERE id=%s", (x.S1,))
                cv = F.add_conversation(c, x, x.S1); F.add_turn(c, cv, "reserved"); return x, "V3"
            if letter == "e":
                c.execute("UPDATE memberships SET anonymized_at=now() WHERE id=%s", (x.S1,)); return x, "V4"
    for letter in "abcde":
        rec = dict(kind="int19", scenario=f"INT-19-corruption-{letter}", order="-", iteration=0, status=PASS, failures=[],
                   inconclusive=[], sqlstates=[])
        try:
            x, expected_v = corrupt(letter)
            v = verify.run_v(rig.fx, org=x.org)
            rec["v"] = verify.v_summary(v); rec["expected_detector"] = expected_v
            if len(v[expected_v]) == 0:
                rec["failures"].append(f"undetected:la corrupcion ({letter}) no fue detectada por {expected_v}")
            # tambien debe detectarse al ejecutar las consultas globales (sin acotar)
            vg = verify.run_v(rig.fx, org=None)
            if len(vg[expected_v]) == 0:
                rec["failures"].append(f"undetected:globales no detectaron ({letter})")
        except Exception as e:
            rec["inconclusive"].append(f"{type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-800:]
        rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
        writer.write(rec); results.append(rec)
    # ---- V6 en esquema auxiliar sin UNIQUE
    rec = dict(kind="int19", scenario="INT-19-V6-sanity", order="-", iteration=0, status=PASS, failures=[], inconclusive=[], sqlstates=[])
    aux = run_.schema + "_v6"
    try:
        with psycopg.connect(config.ADMIN_DSN, autocommit=True) as a:
            a.execute(f"CREATE SCHEMA {aux} AUTHORIZATION pocg_test")
        with db.connect(aux, "v6-aux") as c:
            c.execute(open(os.path.join(ROOT, "sql", "schema.sql")).read())
            c.execute("ALTER TABLE conversations DROP CONSTRAINT conversations_assignment_id_student_membership_id_key")
            x = F.base(c); cv1 = F.add_conversation(c, x, x.S1); cv2 = F.add_conversation(c, x, x.S1)
            v = verify.run_v(c, org=x.org); vg = verify.run_v(c, org=None)
            rec["v"] = verify.v_summary(v)
            if len(v["V6"]) != 1 or len(vg["V6"]) != 1:
                rec["failures"].append(f"undetected:V6 no detecto el duplicado {rec['v']}")
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}")
    finally:
        try:
            with psycopg.connect(config.ADMIN_DSN, autocommit=True) as a:
                a.execute(f"DROP SCHEMA IF EXISTS {aux} CASCADE")
        except Exception: pass
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    writer.write(rec); results.append(rec)
    # ---- autoprueba de V5 con estados falsificados
    rec = dict(kind="int19", scenario="INT-19-V5-selftest", order="-", iteration=0, status=PASS, failures=[], inconclusive=[], sqlstates=[])
    try:
        with rig.fx.transaction():
            x = F.base(rig.fx)
        exp_err = [("ANONYMIZED", x.S1), ("DEFERRED(active_enrollment)", x.S1)]
        e1 = verify.check_v5("ANONYMIZED", rig.fx, x.S1)          # S1 no anonimizado -> debe dar error
        rig.fx.execute("UPDATE memberships SET anonymized_at=now(), status='removed' WHERE id=%s", (x.S1,))
        e2 = verify.check_v5("DEFERRED(active_enrollment)", rig.fx, x.S1)   # anonimizado + sin relacion -> error
        e3 = verify.check_v5("ANONYMIZED", rig.fx, x.S1)          # correcto -> sin errores
        rec["selftest"] = dict(anonymized_false=e1, deferred_but_anonymized=e2, correct=e3)
        if not e1 or not e2 or e3:
            rec["failures"].append(f"undetected:V5 no se comporta como se espera {rec['selftest']}")
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}")
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    writer.write(rec); results.append(rec)
    return results
