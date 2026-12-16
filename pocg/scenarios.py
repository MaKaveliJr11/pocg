"""Registro de escenarios CON-36..CON-40 (C.6): datos, operacion concurrente T2, resultados esperados,
bloqueos esperados y comprobaciones posteriores. T1 es siempre E8a.
Orden A: la operacion concurrente (T2) retiene primero; T1 (E8a) debe observarse bloqueada.
Orden B: E8a (T1) retiene primero; T2 debe observarse bloqueada.
Las desviaciones respecto a la tabla de C.6 estan marcadas D-n y descritas en docs/DESVIACIONES.md."""
from types import SimpleNamespace as NS
from . import fixtures as F
from .ops import E8a, C1, C3, C4, C6, C7, C8, B3, B7, F1, M1


def _one(c, sql, *a):
    r = c.execute(sql, a).fetchone()
    return r[0] if r else None


class Scn:
    def __init__(self, id, setup, t2, member, expect, block, post, note="", t1=None):
        self.id, self.setup, self.t2, self.member = id, setup, t2, member
        self.expect, self.block, self.post, self.note = expect, block, post, note
        self.t1 = t1                   # v0.3.6: T1 distinto de E8a (K2-2: M1 frente a M1)

    def ops(self, x, mut=None):
        mut = mut or {}
        skip = mut.get("skip", ())
        o1 = self.t1(x, skip) if self.t1 else E8a(member=self.member(x), skip=skip)
        o2 = self.t2(x)
        o2.skip |= set(mut.get("skip_t2", ()))
        o2.p.update(mut.get("t2_params", {}))
        if self.t1:
            o1.p.update(mut.get("t2_params", {}))
        return o1, o2


# ------------------------------------------------------------------ setups
def s_base(c):
    return F.base(c)


def s37(variant):
    def f(c):
        x = F.base(c)
        F.add_code(c, x)
        F.add_invitation(c, x)
        if variant == "c":          # inscripcion pending de S1 preparada para C8
            x.E = F.add_enrollment(c, x, x.S1, x.K1, "pending")
        if variant == "e":          # activacion pendiente (D-4): membresia 'suspended' y perfil 'pending'
            c.execute("UPDATE memberships SET status='suspended' WHERE id=%s", (x.S1,))
            c.execute("UPDATE profiles SET account_status='pending' WHERE id=%s", (x.prof_S1,))
        return x
    return f


def s38(c):
    x = F.base(c)
    c.execute("UPDATE classes SET status='archived' WHERE id=%s", (x.K1,))   # D-3
    x.E = F.add_enrollment(c, x, x.S1, x.K1, "active")
    x.conv = F.add_conversation(c, x, x.S1)
    return x


def s39(c):
    x = F.base(c)
    x.E = F.add_enrollment(c, x, x.S1, x.K2, "active")
    return x


# ------------------------------------------------------------------ post-checks (devuelven lista de errores)
def _cnt(c, sql, *a):
    return c.execute(sql, a).fetchone()[0]


def p36a(c, x, order, o1, o2):
    t = _one(c, "SELECT teacher_membership_id FROM classes WHERE id=%s", x.K1)
    want = x.PM if order == "A" else x.P1
    return [] if t == want else [f"post: titular de K1 inesperado (orden {order})"]


def p36b(c, x, order, o1, o2):
    n = _cnt(c, "SELECT count(*) FROM classes WHERE organization_id=%s", x.org)
    want = 4 if order == "A" else 3
    return [] if n == want else [f"post: clases={n}, esperado {want}"]


def p36c(c, x, order, o1, o2):
    st = _one(c, "SELECT status FROM classes WHERE id=%s", x.K2)
    want = "active" if order == "A" else "archived"
    return [] if st == want else [f"post: K2={st}, esperado {want}"]


def p37a(c, x, order, o1, o2):
    n = _cnt(c, "SELECT count(*) FROM class_enrollments WHERE student_membership_id=%s AND class_id=%s", x.S1, x.K1)
    want = 1 if order == "A" else 0
    return [] if n == want else [f"post: inscripciones S1/K1={n}, esperado {want}"]


def p37b(c, x, order, o1, o2):
    n = _cnt(c, "SELECT count(*) FROM class_enrollments WHERE student_membership_id=%s", x.S1)
    u = _cnt(c, "SELECT use_count FROM class_join_codes WHERE id=%s", x.code)
    want = (1, 1) if order == "A" else (0, 0)
    return [] if (n, u) == want else [f"post: (inscripciones, use_count)=({n},{u}), esperado {want}"]


def p37c(c, x, order, o1, o2):
    st = _one(c, "SELECT status FROM class_enrollments WHERE id=%s", x.E)
    return [] if st == "active" else [f"post: inscripcion={st}, esperado active (D-1)"]


def p37d(c, x, order, o1, o2):
    n = _cnt(c, "SELECT count(*) FROM class_enrollments WHERE student_membership_id=%s", x.S1)
    i = _one(c, "SELECT status FROM invitations WHERE id=%s", x.inv)
    want = (1, "accepted") if order == "A" else (0, "pending")
    return [] if (n, i) == want else [f"post: (inscripciones, invitacion)=({n},{i}), esperado {want}"]


def p37e(c, x, order, o1, o2):
    n = _cnt(c, "SELECT count(*) FROM class_enrollments WHERE student_membership_id=%s", x.S1)
    pf = _one(c, "SELECT account_status FROM profiles WHERE id=%s", x.prof_S1)
    want = (1, "active") if order == "A" else (0, "pending")
    return [] if (n, pf) == want else [f"post: (inscripciones, perfil)=({n},{pf}), esperado {want}"]


def p38(c, x, order, o1, o2):
    n = _cnt(c, "SELECT count(*) FROM help_turns h JOIN conversations v ON v.id=h.conversation_id "
                "WHERE v.student_membership_id=%s", x.S1)
    want = 1 if order == "A" else 0
    return [] if n == want else [f"post: turnos de S1={n}, esperado {want}"]


def p39(c, x, order, o1, o2):
    k = _one(c, "SELECT status FROM classes WHERE id=%s", x.K2)
    e = _one(c, "SELECT status FROM class_enrollments WHERE id=%s", x.E)
    want = ("active", "active") if order == "A" else ("active", "removed")
    return [] if (k, e) == want else [f"post: (K2, inscripcion)=({k},{e}), esperado {want}"]


def p40(c, x, order, o1, o2):
    """Un solo cambio: la fila de S1 solo la modifico la transaccion ganadora (su xid == xmin de la fila)."""
    winner = o2 if order == "A" else o1
    xmin = _one(c, "SELECT xmin::text FROM memberships WHERE id=%s", x.S1)
    errs = []
    if xmin != winner.xid:
        errs.append(f"post: xmin de S1={xmin} != xid ganador={winner.xid} (mas de un cambio)")
    n = _cnt(c, "SELECT count(*) FROM memberships WHERE organization_id=%s AND anonymized_at IS NOT NULL", x.org)
    if n != 1:
        errs.append(f"post: anonimizaciones={n}, esperado 1")
    return errs


A = lambda r1, r2: (r1, r2)   # (resultado T1=E8a, resultado T2)
R3 = ("T1", "R3"), ("T2", "R3")

SCENARIOS = [
    Scn("CON-36a", s_base, lambda x: C4(klass=x.K1, new_teacher=x.PM), lambda x: x.PM,
        {"A": A("DEFERRED(active_class)", "OK"), "B": A("ANONYMIZED", "TEACHER_INVALID")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, p36a),
    Scn("CON-36b", s_base, lambda x: C1(org=x.org, teacher=x.PM), lambda x: x.PM,
        {"A": A("DEFERRED(active_class)", "OK"), "B": A("ANONYMIZED", "TEACHER_INVALID")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, p36b),
    Scn("CON-36c", s_base, lambda x: C3(teacher=x.PM, klass=x.K2), lambda x: x.PM,
        {"A": A("DEFERRED(active_class)", "OK"), "B": A("ANONYMIZED", "TEACHER_INVALID")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, p36c),
    Scn("CON-37a", s37("a"), lambda x: C7(student=x.S1, klass=x.K1), lambda x: x.S1,
        {"A": A("DEFERRED(active_enrollment)", "OK"), "B": A("ANONYMIZED", "NOT_FOUND")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, p37a),
    Scn("CON-37b", s37("b"), lambda x: C6(student=x.S1, klass=x.K1, code=x.code), lambda x: x.S1,
        {"A": A("DEFERRED(pending_enrollment)", "OK"), "B": A("ANONYMIZED", "CODE_INVALID")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, p37b),
    Scn("CON-37c", s37("c"), lambda x: C8(student=x.S1, klass=x.K1, enrollment=x.E), lambda x: x.S1,
        {"A": A("DEFERRED(active_enrollment)", "OK"), "B": A("DEFERRED(pending_enrollment)", "OK")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, p37c,
        note="D-1: con la inscripcion pending en K1 (activa) P1>0 tambien en orden B; ver docs/DESVIACIONES.md"),
    Scn("CON-37d", s37("d"), lambda x: B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv), lambda x: x.S1,
        {"A": A("DEFERRED(active_enrollment)", "OK"), "B": A("ANONYMIZED", "INVITATION_INVALID")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, p37d),
    Scn("CON-37e", s37("e"), lambda x: B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv), lambda x: x.S1,
        {"A": A("DEFERRED(active_enrollment)", "OK"), "B": A("ANONYMIZED", "INVITATION_INVALID")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, p37e),
    Scn("CON-38", s38, lambda x: F1(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=x.E),
        lambda x: x.S1,
        {"A": A("DEFERRED(in_flight_turn)", "OK"), "B": A("ANONYMIZED", "NOT_FOUND")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, p38,
        note="D-3: K1 archivada en este escenario para que P1=0 y se ejercite P2"),
    Scn("CON-39", s39, lambda x: C3(teacher=x.PM, klass=x.K2), lambda x: x.S1,
        {"A": A("DEFERRED(active_enrollment)", "OK"), "B": A("ANONYMIZED", "OK")},
        {"A": ("T1", "R4"), "B": ("T2", "R4")}, p39),
    Scn("CON-40", s_base, lambda x: E8a(member=x.S1), lambda x: x.S1,
        {"A": A("ALREADY_ANONYMIZED", "ANONYMIZED"), "B": A("ANONYMIZED", "ALREADY_ANONYMIZED")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, p40),
]
BY_ID = {s.id: s for s in SCENARIOS}


# ------------------------------------------------------------------ v0.3.6: K-1 y K-2 (docs/DECISIONES_v036.md §1-§2)
# No forman parte de la tabla de C.6 (C9-5); son criterios nuevos (V-K1, V-K2) con el mismo metodo: ordenes A/B
# forzados con observacion del bloqueo esperado, carrera libre e invariantes V1-V7.
def s_k1(c):
    x = F.base(c)
    x.pf = F.U(); c.execute("INSERT INTO profiles VALUES (%s,'active')", (x.pf,))
    x.NEW = F.U(); x.NEW2 = F.U()
    return x


def s_k2(c):
    """S_old: membresia del perfil pf retirada SIN anonimizar (reactivable)."""
    x = F.base(c)
    x.pf = F.U(); c.execute("INSERT INTO profiles VALUES (%s,'active')", (x.pf,))
    x.S_old = F.U()
    c.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'student','removed')",
              (x.S_old, x.org, x.pf))
    x.NEW = F.U(); x.NEW2 = F.U()
    return x


def _m(c, mid):
    return c.execute("SELECT status, anonymized_at IS NOT NULL FROM memberships WHERE id=%s", (mid,)).fetchone()


def pk1(c, x, order, o1, o2):
    m = _m(c, x.NEW)
    want = ("removed", True) if order == "A" else ("active", False)
    return [] if m == want else [f"post: membresia nueva {m}, esperado {want}"]


def pk21(c, x, order, o1, o2):
    old, new = _m(c, x.S_old), _m(c, x.NEW)
    e_old = _cnt(c, "SELECT count(*) FROM class_enrollments WHERE student_membership_id=%s AND class_id=%s AND status='active'", x.S_old, x.K1)
    e_new = _cnt(c, "SELECT count(*) FROM class_enrollments WHERE student_membership_id=%s AND class_id=%s AND status='active'", x.NEW, x.K1)
    want = (("active", False), None, 1, 0) if order == "A" else (("removed", True), ("active", False), 0, 1)
    got = (old, new, e_old, e_new)
    return [] if got == want else [f"post: (S_old, NEW, insc S_old, insc NEW)={got}, esperado {want}"]


def pk21b(c, x, order, o1, o2):
    old, new = _m(c, x.S_old), _m(c, x.NEW)
    want = (("removed", True), None) if order == "A" else (("removed", True), ("active", False))
    return [] if (old, new) == want else [f"post: (S_old, NEW)={(old, new)}, esperado {want}"]


def pk22(c, x, order, o1, o2):
    live = c.execute("SELECT id FROM memberships WHERE organization_id=%s AND user_id=%s AND anonymized_at IS NULL", (x.org, x.pf)).fetchall()
    want = [x.NEW2] if order == "A" else [x.NEW]
    got = [r[0] for r in live]
    return [] if [str(u) for u in got] == [str(u) for u in want] else [f"post: membresias vivas {got}, esperado {want}"]


EXTRA = [
    Scn("K1-NF", s_k1, lambda x: M1(org=x.org, profile=x.pf, new_id=x.NEW), lambda x: x.NEW,
        {"A": A("ANONYMIZED", "CREATED"), "B": A("NOT_FOUND", "CREATED")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, pk1,
        note="K-1: E8a sobre un id que un alta concurrente esta creando; en B, M1 debe ESPERAR a E8a (bloqueo por parametro)"),
    Scn("K2-1", s_k2, lambda x: M1(org=x.org, profile=x.pf, new_id=x.NEW, klass=x.K1), lambda x: x.S_old,
        {"A": A("DEFERRED(active_enrollment)", "REACTIVATED"), "B": A("ANONYMIZED", "CREATED")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, pk21,
        note="K-2: reactivar + inscribir frente a E8a; anonimizar es terminal (en B, M1 crea una membresia NUEVA)"),
    Scn("K2-1b", s_k2, lambda x: M1(org=x.org, profile=x.pf, new_id=x.NEW), lambda x: x.S_old,
        {"A": A("ANONYMIZED", "REACTIVATED"), "B": A("ANONYMIZED", "CREATED")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, pk21b, note="K-2: reactivar (sin clase) frente a E8a"),
    Scn("K2-2", s_k1, lambda x: M1(org=x.org, profile=x.pf, new_id=x.NEW2), lambda x: x.S1,
        {"A": A("ALREADY_MEMBER", "CREATED"), "B": A("CREATED", "ALREADY_MEMBER")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, pk22,
        note="K-2: dos altas simultaneas del mismo usuario: la ranura las serializa (nunca 23505 ni duplicado)",
        t1=lambda x, skip: M1(org=x.org, profile=x.pf, new_id=x.NEW, skip=skip)),
]
EXTRA_BY_ID = {s.id: s for s in EXTRA}
# Mutaciones que deben detectarse (validez de las pruebas nuevas)
MUT_K = {
    "MUT-K1_byid_por_lectura": dict(name="MUT-K1_byid_por_lectura", legacy_byid=True, required=["K1-NF"]),
    "MUT-K2_sin_ranura": dict(name="MUT-K2_sin_ranura", skip=("R3S",), skip_t2=("R3S",), required=["K2-2"]),
    "MUT-K2_reactiva_anonimizada": dict(name="MUT-K2_reactiva_anonimizada", t2_params={"_mut_reactivate_anonymized": True},
                                        required=["K2-1", "K2-1b"]),
}

