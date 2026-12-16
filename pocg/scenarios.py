"""Registro de escenarios CON-36..CON-40 (C.6): datos, operacion concurrente T2, resultados esperados,
bloqueos esperados y comprobaciones posteriores. T1 es siempre E8a.
Orden A: la operacion concurrente (T2) retiene primero; T1 (E8a) debe observarse bloqueada.
Orden B: E8a (T1) retiene primero; T2 debe observarse bloqueada.
Las desviaciones respecto a la tabla de C.6 estan marcadas D-n y descritas en docs/DESVIACIONES.md."""
from types import SimpleNamespace as NS
from . import fixtures as F
from .ops import E8a, C1, C3, C4, C6, C7, C8, B3, B7, F1


def _one(c, sql, *a):
    r = c.execute(sql, a).fetchone()
    return r[0] if r else None


class Scn:
    def __init__(self, id, setup, t2, member, expect, block, post, note=""):
        self.id, self.setup, self.t2, self.member = id, setup, t2, member
        self.expect, self.block, self.post, self.note = expect, block, post, note

    def ops(self, x, mut=None):
        skip = (mut or {}).get("skip", ())
        o1 = E8a(member=self.member(x), skip=skip)
        o2 = self.t2(x)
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
