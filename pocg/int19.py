"""INT-19: inyeccion de corrupciones. 20 conjuntos de datos validos (0 hallazgos) + 5 corrupciones manuales (deben detectarse).
(a) estudiante anonimizado con inscripcion active -> V1;  (b) con inscripcion pending -> V1;
(c) profesor anonimizado con clase active -> V2;  (d) estudiante anonimizado con turno reserved -> V3;
(e) membresia anonimizada con estado distinto de removed -> V4.
O-1 (aprobado): los conjuntos validos incluyen turnos 'reserved' YA VENCIDOS (E8a puede anonimizar y V3 no debe
informarlos), y una comprobacion de frontera fija el predicado de vigencia (expires_at > anonymized_at).
Adicionalmente: V6 se valida en un esquema auxiliar sin la UNIQUE (porque con ella no se pueden inyectar duplicados),
y V5 (check_v5) se valida con estados falsificados."""
import random, traceback
import psycopg
from . import pgconn
from . import config, db, fixtures as F, install, verify
from .harness import PASS, FAIL, INCONCLUSIVE, ROOT
from .ops import E8a
import os


def _build_valid(rig, rng):
    """Construye un conjunto VALIDO ejecutando operaciones reales (E8a) sobre estados elegidos al azar."""
    c = rig.fx
    with c.transaction():
        x = F.base(c)
        for s in (x.S1, x.S2, x.S3):
            k = rng.choice(["none", "active_k1", "pending_k1", "active_k2", "turn_reserved", "turn_done", "turn_reserved_expired"])
            if k == "active_k1": F.add_enrollment(c, x, s, x.K1, "active")
            elif k == "pending_k1": F.add_enrollment(c, x, s, x.K1, "pending")
            elif k == "active_k2": F.add_enrollment(c, x, s, x.K2, "active")
            elif k in ("turn_reserved", "turn_done"):
                F.add_enrollment(c, x, s, x.K2, "active")
                cv = F.add_conversation(c, x, s)
                F.add_turn(c, cv, "reserved" if k == "turn_reserved" else "committed")
            elif k == "turn_reserved_expired":      # O-1: sigue 'reserved' tras vencer (J-expire aun no paso)
                cv = F.add_conversation(c, x, s)
                F.add_turn(c, cv, "reserved", "now() - interval '1 minute'")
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
            rec["o1_expired_reserved_of_anonymized"] = rig.fx.execute(
                "SELECT count(*) FROM memberships m JOIN conversations v ON v.student_membership_id=m.id "
                "JOIN help_turns h ON h.conversation_id=v.id WHERE m.organization_id=%s AND m.anonymized_at IS NOT NULL "
                "AND h.status='reserved' AND h.expires_at <= m.anonymized_at", (x.org,)).fetchone()[0]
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
            # v0.3.8 4c: (a) y (b) tambien violan V14, que ahora tiene candado permanente (T-V14): la membresia se retira por
            # inyeccion explicita (pocg_inject, replica; DR6-3b) DESPUES de confirmar el fixture legal.
            if letter in ("a", "b"):
                F.add_enrollment(c, x, x.S1, x.K1, "active" if letter == "a" else "pending")
                x._inject = [("UPDATE memberships SET anonymized_at=now(), status='removed' WHERE id=%s", (x.S1,), "memberships", 1)]
                return x, "V1"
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
            if getattr(x, "_inject", None):
                install.inject_corruption(rig.schema, x._inject)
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
    # ---- O-1: frontera del predicado de vigencia de V3 (mismo que P2: expires_at > instante de anonimizar)
    rec = dict(kind="int19", scenario="INT-19-O1-frontera", order="-", iteration=0, status=PASS, failures=[], inconclusive=[], sqlstates=[])
    try:
        c = rig.fx
        with c.transaction():
            x = F.base(c)
            c.execute("UPDATE memberships SET anonymized_at=now(), status='removed' WHERE id IN (%s,%s)", (x.S1, x.S2))
            F.add_turn(c, F.add_conversation(c, x, x.S1), "reserved", "now()")                          # vence justo al anonimizar
            F.add_turn(c, F.add_conversation(c, x, x.S2), "reserved", "now() + interval '1 microsecond'")  # vigente al anonimizar
        v = verify.run_v(c, org=x.org)
        rows = {str(r[0]) for r in v["V3"]}
        rec["v"] = verify.v_summary(v); rec["v3_members"] = sorted(rows)
        if str(x.S1) in rows: rec["failures"].append("false_positive:V3 informa un turno vencido en el instante de anonimizar")
        if str(x.S2) not in rows: rec["failures"].append("undetected:V3 no informa un turno vigente al anonimizar")
        if verify.run_v(c, org=None)["V3"] and str(x.S2) not in {str(r[0]) for r in verify.run_v(c, org=None)["V3"]}:
            rec["failures"].append("undetected:V3 global no informa el turno vigente")
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-800:]
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    writer.write(rec); results.append(rec)
    # ---- V6 en esquema auxiliar sin UNIQUE
    rec = dict(kind="int19", scenario="INT-19-V6-sanity", order="-", iteration=0, status=PASS, failures=[], inconclusive=[], sqlstates=[])
    aux = run_.schema + "_v6"
    try:
        with pgconn.connect(config.ADMIN_DSN, autocommit=True) as a:
            a.execute(f"CREATE SCHEMA {aux} AUTHORIZATION pocg_owner")
        with db.connect(aux, "v6-aux", role="owner") as c:   # esquema desechable de control del detector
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
            with pgconn.connect(config.ADMIN_DSN, autocommit=True) as a:
                a.execute(f"DROP SCHEMA IF EXISTS {aux} CASCADE")
        except Exception: pass
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    writer.write(rec); results.append(rec)
    # ---- V7 (v0.3.6) en esquema auxiliar sin el indice unico parcial: dos membresias vivas del mismo (organizacion, usuario)
    rec = dict(kind="int19", scenario="INT-19-V7-sanity", order="-", iteration=0, status=PASS, failures=[], inconclusive=[], sqlstates=[])
    aux = run_.schema + "_v7"
    try:
        with pgconn.connect(config.ADMIN_DSN, autocommit=True) as a:
            a.execute(f"CREATE SCHEMA {aux} AUTHORIZATION pocg_owner")
        with db.connect(aux, "v7-aux", role="owner") as c:
            c.execute(open(os.path.join(ROOT, "sql", "schema.sql")).read())
            c.execute("DROP INDEX memberships_live_org_user_role")
            x = F.base(c)
            c.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'student','active')",
                      (F.U(), x.org, x.prof_S1))
            v = verify.run_v(c, org=x.org); vg = verify.run_v(c, org=None)
            rec["v"] = verify.v_summary(v)
            if len(v["V7"]) != 1 or len(vg["V7"]) != 1:
                rec["failures"].append(f"undetected:V7 no detecto la membresia viva duplicada {rec['v']}")
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}")
    finally:
        try:
            with pgconn.connect(config.ADMIN_DSN, autocommit=True) as a:
                a.execute(f"DROP SCHEMA IF EXISTS {aux} CASCADE")
        except Exception: pass
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    writer.write(rec); results.append(rec)
    # ---- V8 y V9 (v0.3.7): control negativo en un ESQUEMA AUXILIAR (no toca el esquema de la etapa: A1-R2 necesita las
    # corrupciones que INT-19 deja en el). Relaciones cruzadas inyectadas a mano: una inscripcion de un estudiante de la
    # organizacion B en una clase de A, una inscripcion de un PROFESOR y una conversacion de B sobre una actividad de A.
    rec = dict(kind="int19", scenario="INT-19-V8V9-sanity", order="-", iteration=0, status=PASS, failures=[], inconclusive=[], sqlstates=[])
    aux = run_.schema + "_v8"
    try:
        with pgconn.connect(config.ADMIN_DSN, autocommit=True) as a:
            a.execute(f"CREATE SCHEMA {aux} AUTHORIZATION pocg_owner")
        with db.connect(aux, "v8-aux", role="owner") as c:
            c.execute(open(os.path.join(ROOT, "sql", "schema.sql")).read())
            x = F.base(c)
            orgB, SB = F.U(), F.U()
            c.execute("INSERT INTO organizations VALUES (%s,'active')", (orgB,))
            c.execute("INSERT INTO memberships (id, organization_id, role, status) VALUES (%s,%s,'student','active')", (SB, orgB))
            clean = verify.v_summary(verify.run_v(c, org=None))
            F.add_enrollment(c, x, SB, x.K1, "active")            # V8: otra organizacion
            F.add_enrollment(c, x, x.P1, x.K3, "active")          # V8: rol profesor
            F.add_conversation(c, x, SB)                          # V9: conversacion cruzada
            vb = verify.run_v(c, org=orgB); va = verify.run_v(c, org=x.org); vg = verify.run_v(c, org=None)
            rec.update(v_before=clean, v_orgA=verify.v_summary(va), v_orgB=verify.v_summary(vb), v_global=verify.v_summary(vg))
            if clean.get("V8") or clean.get("V9"):
                rec["failures"].append(f"false_positive:V8/V9 con datos validos {clean}")
            if len(vb["V8"]) != 1 or len(va["V8"]) != 1 or len(vb["V9"]) != 1:
                rec["failures"].append(f"undetected:V8/V9 no detectaron las relaciones cruzadas A={rec['v_orgA']} B={rec['v_orgB']}")
            if len(vg["V8"]) != 2 or len(vg["V9"]) != 1:
                rec["failures"].append(f"undetected:V8/V9 globales {rec['v_global']}")
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}")
    finally:
        try:
            with pgconn.connect(config.ADMIN_DSN, autocommit=True) as a:
                a.execute(f"DROP SCHEMA IF EXISTS {aux} CASCADE")
        except Exception: pass
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    writer.write(rec); results.append(rec)
    # ---- V10 (v0.3.8 etapa 4d, H25): titular de otra organizacion o sin rol de profesor. Control negativo en esquema auxiliar
    # (sin disparadores ni guardia): los datos validos dan 0 y las dos corrupciones se detectan, acotadas y globales.
    rec = dict(kind="int19", scenario="INT-19-V10-sanity", order="-", iteration=0, status=PASS, failures=[], inconclusive=[], sqlstates=[])
    aux = run_.schema + "_v10"
    try:
        with pgconn.connect(config.ADMIN_DSN, autocommit=True) as a:
            a.execute(f"CREATE SCHEMA {aux} AUTHORIZATION pocg_owner")
        with db.connect(aux, "v10-aux", role="owner") as c:
            c.execute(open(os.path.join(ROOT, "sql", "schema.sql")).read())
            x = F.base(c)
            orgB, TB = F.U(), F.U()
            c.execute("INSERT INTO organizations VALUES (%s,'active')", (orgB,))
            c.execute("INSERT INTO memberships (id, organization_id, role, status) VALUES (%s,%s,'teacher','active')", (TB, orgB))
            clean = verify.v_summary(verify.run_v(c, org=None))
            c.execute("UPDATE classes SET teacher_membership_id=%s WHERE id=%s", (TB, x.K1))     # titular de otra organizacion
            c.execute("UPDATE classes SET teacher_membership_id=%s WHERE id=%s", (x.S1, x.K3))   # titular con rol estudiante
            va = verify.run_v(c, org=x.org); vg = verify.run_v(c, org=None)
            rec.update(v_before=clean, v_orgA=verify.v_summary(va), v_global=verify.v_summary(vg))
            if clean.get("V10"):
                rec["failures"].append(f"false_positive:V10 con datos validos {clean}")
            if len(va["V10"]) != 2 or len(vg["V10"]) != 2:
                rec["failures"].append(f"undetected:V10 no detecto las dos corrupciones A={rec['v_orgA']} global={rec['v_global']}")
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}")
    finally:
        try:
            with pgconn.connect(config.ADMIN_DSN, autocommit=True) as a:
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
