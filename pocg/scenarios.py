"""Registro de escenarios CON-36..CON-40 (C.6): datos, operacion concurrente T2, resultados esperados,
bloqueos esperados y comprobaciones posteriores. T1 es siempre E8a.
Orden A: la operacion concurrente (T2) retiene primero; T1 (E8a) debe observarse bloqueada.
Orden B: E8a (T1) retiene primero; T2 debe observarse bloqueada.
Las desviaciones respecto a la tabla de C.6 estan marcadas D-n y descritas en docs/DESVIACIONES.md."""
from types import SimpleNamespace as NS
from . import fixtures as F
from .ops import RevokeInvitation, RevokeCode, OrgUpdate, AddSeats, CancelSeats, ArchiveClass, B3, E8a, C1, C3, C4, C6, C7, C8, B3, B7, F1, M1, Unenroll


def _one(c, sql, *a):
    r = c.execute(sql, a).fetchone()
    return r[0] if r else None


class Scn:
    def __init__(self, id, setup, t2, member, expect, block, post, note="", t1=None, race_only=False):
        self.id, self.setup, self.t2, self.member = id, setup, t2, member
        self.expect, self.block, self.post, self.note = expect, block, post, note
        self.t1 = t1                   # v0.3.6: T1 distinto de E8a (K2-2: M1 frente a M1)
        self.race_only = race_only     # v0.3.7: sin bloqueo observable en orden forzado (dos altas con R3 compartido)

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
        if variant == "e":          # activacion pendiente (v0.3.8 X1): perfil nuevo 'provisioned' y membresia 'pending'
            F.make_pending_activation(c, x)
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
    want = (1, "active") if order == "A" else (0, "provisioned")   # v0.3.8 X1: 'pending' -> 'provisioned'
    return [] if (n, pf) == want else [f"post: (inscripciones, perfil)=({n},{pf}), esperado {want}"]


def p38(c, x, order, o1, o2):
    n = _cnt(c, "SELECT count(*) FROM help_turns h JOIN conversations v ON v.id=h.conversation_id "
                "WHERE v.student_membership_id=%s", x.S1)
    want = 0                                   # X6 (4d): F1 no escribe con la clase archivada; en B, S1 ya esta anonimizada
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
        {"A": A("ANONYMIZED", "ASSIGNMENT_UNAVAILABLE"), "B": A("ANONYMIZED", "NOT_FOUND")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, p38,
        note="X6 (v0.3.8 etapa 4d, fila corregida de DISENO_v038 §14): con K1 archivada F1 ya no escribe -> "
             "ASSIGNMENT_UNAVAILABLE reteniendo R3 C; E8a espera y anonimiza (sin turno). P2 se ejercita en CON-38p/q"),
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
        {"A": A("DEFERRED(active_enrollment)", "REACTIVATED/CREATED"), "B": A("ANONYMIZED", "CREATED/CREATED")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, pk21,
        note="K-2: reactivar + inscribir frente a E8a; anonimizar es terminal (en B, M1 crea una membresia NUEVA). "
             "v0.3.7 D4: con klass, M1 devuelve 'MEMBRESIA/INSCRIPCION' (cambio de contrato documentado; antes solo la membresia)"),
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



# ------------------------------------------------------------------ v0.3.7: reinscripcion y relaciones (docs/DECISIONES_v037.md)
# Criterio nuevo V-R (no forma parte de la tabla de C.6). Mismo metodo que V-K: ordenes A/B forzados con el bloqueo esperado
# observado, carrera libre, invariantes V1-V9 y comprobacion del ESTADO FINAL de la fila (no solo de la ausencia de errores).
def _enr_row(c, x, eid=None):
    return c.execute("SELECT id, status FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", (x.K1, x.S1)).fetchone()


def s_r(state, code=False, inv=False, b7=False, other_org=False):
    """Base + inscripcion (S1, K1) en `state` (None = sin fila). removed lleva removed_at y removal_reason (D6)."""
    def f(c):
        x = F.base(c)
        x.E = None
        if state:
            x.E = F.add_enrollment(c, x, x.S1, x.K1, state)
            if state == "removed":
                c.execute("UPDATE class_enrollments SET removed_at=now() - interval '1 day', removal_reason='manual' WHERE id=%s", (x.E,))
        if code: F.add_code(c, x)
        if inv: F.add_invitation(c, x)
        if b7:
            F.make_pending_activation(c, x)
        x.NEW = F.U()
        if other_org:          # estudiante SB de OTRA organizacion
            x.orgB, x.SB = F.U(), F.U()
            c.execute("INSERT INTO organizations VALUES (%s,'active')", (x.orgB,))
            c.execute("INSERT INTO memberships (id, organization_id, role, status) VALUES (%s,%s,'student','active')", (x.SB, x.orgB))
        return x
    return f


def pr(final_by_order, use=None, inv=None):
    """Post: estado final de la inscripcion (S1, K1) por orden; opcionalmente use_count del codigo y estado de la invitacion."""
    def f(c, x, order, o1, o2):
        r = _enr_row(c, x)
        got = [r[1] if r else None]
        want = [final_by_order[order]]
        if use is not None:
            got.append(_cnt(c, "SELECT use_count FROM class_join_codes WHERE id=%s", x.code)); want.append(use[order])
        if inv is not None:
            got.append(_one(c, "SELECT status FROM invitations WHERE id=%s", x.inv)); want.append(inv[order])
        n = _cnt(c, "SELECT count(*) FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", x.K1, x.S1)
        errs = [] if got == want else [f"post: (inscripcion, uso, invitacion)={got}, esperado {want}"]
        if n > 1: errs.append(f"post: {n} filas para (K1, S1)")
        if r and r[1] != "removed" and x.E and str(r[0]) != str(x.E):
            errs.append("post: la reactivacion creo otra fila en lugar de reutilizar la historica")
        return errs
    return f


def pr_m1(order_member):
    def f(c, x, order, o1, o2):
        mem = x.S1 if order_member[order] == "S1" else x.NEW
        st = _one(c, "SELECT status FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", x.K1, mem)
        old = _one(c, "SELECT status FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", x.K1, x.S1)
        want = ("active", "active") if order == "A" else ("active", "removed")
        return [] if (st, old) == want else [f"post: (inscripcion de la membresia final, inscripcion de S1)={(st, old)}, esperado {want}"]
    return f


def px(c, x, order, o1, o2):
    n = _cnt(c, "SELECT count(*) FROM class_enrollments WHERE student_membership_id=%s", x.SB)
    return [] if n == 0 else [f"post: inscripcion cruzada creada ({n})"]


_UN = lambda x, skip=(): Unenroll(student=x.S1, klass=x.K1, enrollment=x.E, skip=skip)
_C7 = lambda x, skip=(): C7(student=x.S1, klass=x.K1, skip=skip)
_C6 = lambda x, skip=(): C6(student=x.S1, klass=x.K1, code=x.code, skip=skip)
_B3 = lambda x, skip=(): B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv, skip=skip)
_B7 = lambda x, skip=(): B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv, skip=skip)
_S1 = lambda x: x.S1

EXTRA_R = [
    # UNENROLL frente a reinscripcion (T1 = UNENROLL)
    Scn("R-UN-C7", s_r("active"), _C7, _S1, {"A": A("OK", "ALREADY_ENROLLED"), "B": A("OK", "REACTIVATED")},
        {"A": ("T1", "R7"), "B": ("T2", "R7")}, pr({"A": "removed", "B": "active"}), t1=_UN,
        note="R3 y R4 compartidos: serializa R7 X; en B, C7 relee la fila retirada bajo R7 y la reactiva"),
    Scn("R-UN-C6", s_r("active", code=True), _C6, _S1, {"A": A("OK", "ALREADY_ENROLLED"), "B": A("OK", "REACTIVATED_PENDING")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, pr({"A": "removed", "B": "pending"}, use={"A": 0, "B": 1}), t1=_UN,
        note="D1: activa -> exito idempotente sin gastar uso; retirada -> pending gastando un uso"),
    Scn("R-UN-B3", s_r("active", inv=True), _B3, _S1, {"A": A("OK", "ALREADY_ENROLLED"), "B": A("OK", "REACTIVATED")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, pr({"A": "removed", "B": "active"}, inv={"A": "accepted", "B": "accepted"}), t1=_UN),
    Scn("R-UN-B7", s_r("pending", inv=True, b7=True), _B7, _S1, {"A": A("OK", "PROMOTED"), "B": A("OK", "REACTIVATED")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, pr({"A": "removed", "B": "active"}, inv={"A": "accepted", "B": "accepted"}), t1=_UN,
        note="v0.3.8 (DISENO_v038 §15): S pending + perfil provisioned + inscripcion PENDING (con la inscripcion active, S "
             "pending violaria V14 y B7 responde INTERNAL). A: B7 promueve y UNENROLL retira; B: UNENROLL retira y B7 reactiva"),
    # dos reinscripciones simultaneas de la misma fila retirada
    Scn("R-RE-C7C7", s_r("removed"), _C7, _S1, {"A": A("ALREADY_ENROLLED", "REACTIVATED"), "B": A("REACTIVATED", "ALREADY_ENROLLED")},
        {"A": ("T1", "R4K"), "B": ("T2", "R4K")}, pr({"A": "active", "B": "active"}), t1=_C7,
        note="las dos comparten R3/R4 y, desde la 4c, R4^2 X de la clase (que ahora decide antes que R7); la segunda ve la fila "
             "ya activa"),
    Scn("R-RE-C6B3", s_r("removed", code=True, inv=True), _B3, _S1,
        {"A": A("ALREADY_ENROLLED", "REACTIVATED"), "B": A("REACTIVATED_PENDING", "PROMOTED")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")},
        pr({"A": "active", "B": "active"}, use={"A": 0, "B": 1}, inv={"A": "accepted", "B": "accepted"}), t1=_C6),
    # dos altas simultaneas sin fila previa (solo carrera: con R3 compartido no hay espera observable antes del INSERT)
    Scn("R-CR-C7C7", s_r(None), _C7, _S1, {"A": A("ALREADY_ENROLLED", "OK"), "B": A("OK", "ALREADY_ENROLLED")},
        {"A": ("T1", "R7"), "B": ("T2", "R7")}, pr({"A": "active", "B": "active"}), t1=_C7, race_only=True,
        note="el perdedor espera al INSERT del ganador (indice unico), relee y bloquea la fila con R7 X"),
    # E8a frente a la reactivacion de una inscripcion (T1 = E8a sobre S1)
    Scn("R-E8a-C7", s_r("removed"), _C7, _S1, {"A": A("DEFERRED(active_enrollment)", "REACTIVATED"), "B": A("ANONYMIZED", "NOT_FOUND")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, pr({"A": "active", "B": "removed"})),
    Scn("R-E8a-C6", s_r("removed", code=True), _C6, _S1,
        {"A": A("DEFERRED(pending_enrollment)", "REACTIVATED_PENDING"), "B": A("ANONYMIZED", "CODE_INVALID")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, pr({"A": "pending", "B": "removed"}, use={"A": 1, "B": 0})),
    Scn("R-E8a-B3", s_r("removed", inv=True), _B3, _S1,
        {"A": A("DEFERRED(active_enrollment)", "REACTIVATED"), "B": A("ANONYMIZED", "INVITATION_INVALID")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, pr({"A": "active", "B": "removed"}, inv={"A": "accepted", "B": "pending"})),
    Scn("R-E8a-M1", s_r("removed"), lambda x: M1(org=x.org, profile=x.prof_S1, new_id=x.NEW, klass=x.K1), _S1,
        {"A": A("DEFERRED(active_enrollment)", "ALREADY_MEMBER/REACTIVATED"), "B": A("ANONYMIZED", "CREATED/CREATED")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, pr_m1({"A": "S1", "B": "NEW"}),
        note="D4: M1 con membresia activa asegura la inscripcion; en B, anonimizar es terminal y M1 crea membresia e inscripcion nuevas"),
    # identificadores de otra organizacion bajo concurrencia: nunca se crea la relacion cruzada
    Scn("R-X-ORG", s_r(None, other_org=True), lambda x: C7(student=x.SB, klass=x.K1), lambda x: x.SB,
        {"A": A("ANONYMIZED", "NOT_FOUND"), "B": A("ANONYMIZED", "NOT_FOUND")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, px,
        note="C7 de un estudiante de otra organizacion frente a E8a de ese estudiante"),
]
EXTRA_R_BY_ID = {s.id: s for s in EXTRA_R}
MUT_R = {
    "MUT-R1_conflicto_como_inscrito": dict(name="MUT-R1_conflicto_como_inscrito", legacy_enroll=True,
                                           required=["R-UN-C7", "R-RE-C7C7", "R-E8a-C7"]),
    "MUT-R2_sin_R7": dict(name="MUT-R2_sin_R7", skip=("R7",), skip_t2=("R7",), required=["R-UN-C7", "R-RE-C7C7"]),
}


# ------------------------------------------------------------------ v0.3.7 cierre D1: R2 C de M1 frente a escrituras del perfil
# La unica operacion que escribe profiles es B7 (R2 X; la guardia deniega cualquier otra escritura de profiles). M1 decide
# `CREATED` o `PROFILE_INVALID` segun el estado del perfil (D5). M1 actua en OTRA organizacion (O2) para que el unico conflicto
# entre las dos sea R2: si M1 no tomara R2 C, podria confirmar una decision tomada con un estado del perfil que B7 ya ha cambiado
# (en la carrera: commit de B7 antes que el de M1 con el resultado del orden A -> `commit_order`).
def s_p(c):
    x = s_r(None, inv=True, b7=True)(c)       # S1 suspended + perfil pending + invitacion (K1, S1): activacion pendiente (D-4)
    x.O2 = F.U()
    c.execute("INSERT INTO organizations VALUES (%s,'active')", (x.O2,))
    return x


def pp(o2_by_order):
    """Post: B7 completo (perfil, membresia, inscripcion, invitacion) y la membresia de M1 en O2 segun el orden; V1-V9 en O2."""
    from . import verify

    def f(c, x, order, o1, o2):
        got = [_one(c, "SELECT account_status FROM profiles WHERE id=%s", x.prof_S1),
               _one(c, "SELECT status FROM memberships WHERE id=%s", x.S1),
               _one(c, "SELECT status FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", x.K1, x.S1),
               _one(c, "SELECT status FROM invitations WHERE id=%s", x.inv),
               _one(c, "SELECT status FROM memberships WHERE organization_id=%s AND user_id=%s", x.O2, x.prof_S1)]
        want = ["active", "active", "active", "accepted", o2_by_order[order]]
        errs = [] if got == want else [f"post: (perfil, S1, inscripcion, invitacion, membresia en O2)={got}, esperado {want}"]
        v = verify.run_v(c, org=x.O2)
        if not verify.v_clean(v):
            errs.append(f"post: V en O2 {verify.v_summary(v)}")
        return errs
    return f


_M1p = lambda target: (lambda x: M1(org=x.O2, profile=x.prof_S1, new_id=x.NEW, target_status=target))
EXTRA_P = [
    Scn("P-B7-M1s", s_p, _M1p("pending"), _S1, {"A": A("OK", "CREATED"), "B": A("OK", "CREATED")},
        {"A": ("T1", "R2"), "B": ("T2", "R2")}, pp({"A": "pending", "B": "pending"}), t1=_B7,
        note="v0.3.8 §11.1: M1 pending (B5) admite perfil provisioned o active, asi que el resultado ya no depende del orden; "
             "sigue exigiendo la espera en R2 (orden A: B7 espera a M1; orden B: M1 espera a B7). El identificador se conserva"),
    Scn("P-B7-M1a", s_p, _M1p("active"), _S1, {"A": A("OK", "PROFILE_INVALID"), "B": A("OK", "CREATED")},
        {"A": ("T1", "R2"), "B": ("T2", "R2")}, pp({"A": None, "B": "active"}), t1=_B7,
        note="M1 active exige perfil active. A: M1 ve pending -> PROFILE_INVALID y B7 espera. B: M1 espera a B7 y relee active -> CREATED"),
]


# v0.3.8 etapa 3 (DISENO_v038 §10 y §22.1): R-C8-B7. Usuario U con perfil P provisioned; S1 pending en O1 con E pending en K1;
# S2 pending en O2 con invitacion de activacion en K2. T1 = B7(S2), T2 = C8(S1, K1, E). Unica clave comun: R2 de P.
def s_c8b7(c):
    x = F.base(c)
    F.make_pending_activation(c, x)                                   # P provisioned, S1 pending
    x.E = F.add_enrollment(c, x, x.S1, x.K1, "pending")
    x.O2, x.T2m, x.K2b, x.S2b, x.inv2 = F.U(), F.U(), F.U(), F.U(), F.U()
    c.execute("INSERT INTO organizations VALUES (%s,'active')", (x.O2,))
    c.execute("INSERT INTO memberships (id, organization_id, role, status) VALUES (%s,%s,'teacher','active')", (x.T2m, x.O2))
    c.execute("INSERT INTO classes (id, organization_id, teacher_membership_id, status) VALUES (%s,%s,%s,'active')", (x.K2b, x.O2, x.T2m))
    c.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'student','pending')",
              (x.S2b, x.O2, x.prof_S1))
    c.execute("INSERT INTO invitations (id, class_id, membership_id, status, expires_at) VALUES (%s,%s,%s,'pending', now() + interval '1 day')", (x.inv2, x.K2b, x.S2b))
    return x


def p_c8b7(c, x, order, o1, o2):
    from . import verify
    got = [_one(c, "SELECT account_status FROM profiles WHERE id=%s", x.prof_S1),
           _one(c, "SELECT status FROM memberships WHERE id=%s", x.S2b),
           _one(c, "SELECT status FROM memberships WHERE id=%s", x.S1),
           _one(c, "SELECT status FROM class_enrollments WHERE id=%s", x.E)]
    want = {"A": ["active", "active", "pending", "pending"], "B": ["active", "active", "active", "active"]}[order]
    errs = [] if got == want else [f"post: (perfil, S2, S1, E)={got}, esperado {want}"]
    for org in (x.org, x.O2):
        v = verify.run_v(c, org=org)
        if not verify.v_clean(v):
            errs.append(f"post: V en {org} {verify.v_summary(v)}")
    return errs


EXTRA_P.append(Scn("R-C8-B7", s_c8b7, lambda x: C8(student=x.S1, klass=x.K1, enrollment=x.E), _S1,
                   {"A": A("OK", "INVALID_STATE_TRANSITION"), "B": A("OK", "OK")},
                   {"A": ("T1", "R2"), "B": ("T2", "R2")}, p_c8b7,
                   t1=lambda x, skip=(): B7(profile=x.prof_S1, student=x.S2b, klass=x.K2b, invitation=x.inv2, skip=skip),
                   note="DA-1: A: C8 retiene R2 C y ve P provisioned -> INVALID_STATE_TRANSITION; B7 espera en R2 X -> OK. "
                        "B: B7 retiene R2 X; C8 espera en R2 C, relee P active -> OK y activa S1 y E"))
EXTRA_P_BY_ID = {s.id: s for s in EXTRA_P}
MUT_P = {
    "MUT-P1_M1_sin_R2": dict(name="MUT-P1_M1_sin_R2", skip_t2=("R2",), required=["P-B7-M1s", "P-B7-M1a"]),
    # v0.3.8 etapa 3: C8 sin R2 (MUT-C8-R2) y sin la precondicion de perfil (MUT-V13-C8P), en R-C8-B7
    "MUT-C8-R2": dict(name="MUT-C8-R2", skip_t2=("R2",), required=["R-C8-B7"]),
    "MUT-V13-C8P": dict(name="MUT-V13-C8P", t2_params={"_mut_no_profile_check": True}, required=["R-C8-B7"]),
}



# ================================================================== v0.3.8: escenarios concurrentes de la etapa 4 (etapa vscen)
# Convencion de Scn: en el orden A empieza T2 y T1 espera en el paso indicado; en el orden B empieza T1 y espera T2.
def s_rev_b7(c):
    x = F.base(c); F.make_pending_activation(c, x); F.add_invitation(c, x); return x


def s_rev_b3(c):
    x = F.base(c); F.add_invitation(c, x); return x


def _post_v(want_by_order, reads):
    """Post generico: reads(c, x) -> lista de valores; want_by_order[order] -> lista esperada; ademas V1-V14 de la organizacion."""
    from . import verify
    def f(c, x, order, o1, o2):
        got = reads(c, x); want = want_by_order[order]
        errs = [] if got == want else [f"post: {got}, esperado {want}"]
        v = verify.run_v(c, org=x.org)
        if not verify.v_clean(v):
            errs.append(f"post: V {verify.v_summary(v)}")
        return errs
    return f


_r_b7 = lambda c, x: [_one(c, "SELECT status FROM invitations WHERE id=%s", x.inv),
                      _one(c, "SELECT account_status FROM profiles WHERE id=%s", x.prof_S1)]
_r_b3 = lambda c, x: [_one(c, "SELECT status FROM invitations WHERE id=%s", x.inv),
                      _cnt(c, "SELECT count(*) FROM class_enrollments WHERE student_membership_id=%s", x.S1)]
_r_org = lambda c, x: [_one(c, "SELECT status FROM organizations WHERE id=%s", x.org),
                       _one(c, "SELECT account_status FROM profiles WHERE id=%s", x.prof_S1)]
_REV = lambda x, skip=(): RevokeInvitation(invitation=x.inv, skip=skip)
_ORGS = lambda x, skip=(): OrgUpdate(org=x.org, status="suspended", skip=skip)

EXTRA_V = [
    Scn("T-REV-B7", s_rev_b7, _B7, _S1, {"A": A("INVALID_STATE_TRANSITION", "OK"), "B": A("OK", "INVITATION_INVALID")},
        {"A": ("T1", "R6"), "B": ("T2", "R6")}, _post_v({"A": ["accepted", "active"], "B": ["revoked", "provisioned"]}, _r_b7),
        t1=_REV, note="DA-2: R6 X serializa REVOKE_INV y B7. A: B7 acepta y la revocacion llega tarde; B: revocada antes, B7 ve revoked"),
    Scn("T-REV-B3", s_rev_b3, _B3, _S1, {"A": A("INVALID_STATE_TRANSITION", "OK"), "B": A("OK", "INVITATION_INVALID")},
        {"A": ("T1", "R6"), "B": ("T2", "R6")}, _post_v({"A": ["accepted", 1], "B": ["revoked", 0]}, _r_b3),
        t1=_REV, note="DA-2: como T-REV-B7, con B3"),
    Scn("T-ORG-B7", s_rev_b7, _B7, _S1, {"A": A("OK", "OK"), "B": A("OK", "ORG_UNAVAILABLE")},
        {"A": ("T1", "R1"), "B": ("T2", "R1")}, _post_v({"A": ["suspended", "active"], "B": ["suspended", "provisioned"]}, _r_org),
        t1=_ORGS, note="DA-3: B7 toma R1 C de la organizacion de S. A: B7 activa y la suspension espera; B: suspendida antes, "
                       "B7 espera en R1 y responde ORG_UNAVAILABLE"),
]


# --- v0.3.8 etapa 4b: C6 concurrente (DISENO_v038 §7, §8, §12.1, §22). En todos, T2 es C6 (las mutaciones omiten pasos de T2).
def _newprof(c):
    p = F.U(); c.execute("INSERT INTO profiles VALUES (%s,'active')", (p,)); return p


def s_use(max_uses, mode="code_with_approval", reactivate=False):
    """Dos actores nuevos P1 y P2 (perfiles active) canjean el mismo codigo de K1. reactivate: P1 tiene una membresia removed."""
    def f(c):
        x = F.base(c); F.set_mode(c, x.org, mode)
        x.PA, x.PB, x.NA, x.NB = _newprof(c), _newprof(c), F.U(), F.U()
        if reactivate:
            x.MA = F.U()
            c.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'student','removed')",
                      (x.MA, x.org, x.PA))
        F.add_code(c, x, max_uses=max_uses)
        return x
    return f


def _live(c, org, prof):
    return _one(c, "SELECT status FROM memberships WHERE organization_id=%s AND user_id=%s AND anonymized_at IS NULL", org, prof)


def _uses(c, x):
    return _one(c, "SELECT use_count FROM class_join_codes WHERE id=%s", x.code)


_C6A = lambda x, skip=(): C6(profile=x.PA, code=x.code, new_id=x.NA, skip=skip)
_C6B = lambda x: C6(profile=x.PB, code=x.code, new_id=x.NB)
_r_use = lambda c, x: [_live(c, x.org, x.PA), _live(c, x.org, x.PB), _uses(c, x)]


def s_rev_c6(c):
    x = F.base(c); F.set_mode(c, x.org, "code_auto"); x.PB, x.NB = _newprof(c), F.U(); F.add_code(c, x); return x


def s_c6_c8(c):
    """S1 pending (perfil active) con E pending en K1; codigo de K1 (code_auto: fila U6) y codigo de K3 (fila A4/A7)."""
    x = F.base(c); F.set_mode(c, x.org, "code_auto")
    c.execute("UPDATE memberships SET status='pending' WHERE id=%s", (x.S1,))
    x.E = F.add_enrollment(c, x, x.S1, x.K1, "pending")
    F.add_code(c, x); x.codeK1 = x.code
    F.add_code(c, x, klass=x.K3); x.codeK3 = x.code
    return x


def p_c6_c8(c, x, order, o1, o2):
    errs = _post_v({"A": ["active", "active"], "B": ["active", "active"]},
                   lambda c, x: [_one(c, "SELECT status FROM memberships WHERE id=%s", x.S1),
                                 _one(c, "SELECT status FROM class_enrollments WHERE id=%s", x.E)])(c, x, order, o1, o2)
    want = {"A": ("pending", "pending"), "B": ("active", "active")}[order]     # lo que C6 persistio/vio en su instante
    if (o2.membership_status, o2.enrollment_status) != want:
        errs.append(f"respuesta de C6 {(o2.membership_status, o2.enrollment_status)}, esperado {want}")
    return errs


def p_c6_c8_k3(c, x, order, o1, o2):
    errs = _post_v({"A": ["active", "active", "pending"], "B": ["active", "active", "active"]},
                   lambda c, x: [_one(c, "SELECT status FROM memberships WHERE id=%s", x.S1),
                                 _one(c, "SELECT status FROM class_enrollments WHERE id=%s", x.E),
                                 _one(c, "SELECT status FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s",
                                      x.K3, x.S1)])(c, x, order, o1, o2)
    want = {"A": "pending", "B": "active"}[order]
    if o2.membership_status != want:
        errs.append(f"C6.membership_status={o2.membership_status}, esperado {want} (lo persistido en su instante)")
    return errs


def s_c6_m1(c):
    x = F.base(c); F.set_mode(c, x.org, "code_with_approval"); x.PB, x.NB, x.NM = _newprof(c), F.U(), F.U(); F.add_code(c, x)
    return x


def s_act_c6(c):
    x = s_rev_b7(c); F.set_mode(c, x.org, "code_auto"); F.add_code(c, x, klass=x.K3); return x


def s_p_b7_c6(c):
    """Activacion pendiente de S1 (perfil provisioned) en la organizacion A y un codigo de OTRA organizacion (code_with_approval)
    donde el perfil aun no es miembro: B7 y C6 solo comparten R2 del perfil (ni R1, ni ranura, ni R3, ni R7)."""
    x = s_rev_b7(c); y = F.base(c); F.set_mode(c, y.org, "code_with_approval"); F.add_code(c, y)
    x.org2, x.K1b, x.code2, x.N2 = y.org, y.K1, y.code, F.U()
    return x


def p_p_b7_c6(c, x, order, o1, o2):
    from . import verify
    got = [_one(c, "SELECT account_status FROM profiles WHERE id=%s", x.prof_S1), _live(c, x.org2, x.prof_S1),
           _one(c, "SELECT e.status FROM class_enrollments e JOIN memberships m ON m.id=e.student_membership_id "
                   "WHERE e.class_id=%s AND m.user_id=%s", x.K1b, x.prof_S1)]
    want = {"A": ["active", None, None], "B": ["active", "pending", "pending"]}[order]
    errs = [] if got == want else [f"post: {got}, esperado {want}"]
    for org in (x.org, x.org2):
        v = verify.run_v(c, org=org)
        if not verify.v_clean(v): errs.append(f"post: V {verify.v_summary(v)}")
    return errs


def s_act_b3(c):
    """Activacion pendiente de S1 (invitacion de activacion a K1) y ademas una invitacion de clase a K3 para el mismo S1."""
    x = s_rev_b7(c); inv_act = x.inv; F.add_invitation(c, x, klass=x.K3); x.inv3 = x.inv; x.inv = inv_act
    return x


_K3e = lambda c, x: _one(c, "SELECT status FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", x.K3, x.S1)

EXTRA_V += [
    Scn("T-USE-1", s_use(1), _C6B, _S1, {"A": A("CODE_INVALID", "OK"), "B": A("OK", "CODE_INVALID")},
        {"A": ("T1", "R4K"), "B": ("T2", "R4K")}, _post_v({"A": [None, "pending", 1], "B": ["pending", None, 1]}, _r_use),
        t1=_C6A, note="DA-4: ultimo uso disputado por dos altas nuevas (A1/A1); desde la 4c los serializa primero R4^2 X de "
                      "la clase del codigo (R6 X sigue serializando REVOKE_CODE frente a C6); use_count nunca supera max_uses"),
    Scn("T-USE-2", s_use(1, reactivate=True), _C6B, _S1, {"A": A("CODE_INVALID", "OK"), "B": A("OK", "CODE_INVALID")},
        {"A": ("T1", "R4K"), "B": ("T2", "R4K")}, _post_v({"A": ["removed", "pending", 1], "B": ["pending", None, 1]}, _r_use),
        t1=_C6A, note="DA-4: ultimo uso, reactivacion (A2) frente a alta nueva (A1)"),
    Scn("T-USE-3", s_use(None), _C6B, _S1, {"A": A("OK", "OK"), "B": A("OK", "OK")},
        {"A": ("T1", "R4K"), "B": ("T2", "R4K")}, _post_v({"A": ["pending", "pending", 2], "B": ["pending", "pending", 2]}, _r_use),
        t1=_C6A, note="DA-4: max_uses NULL (ilimitado): los dos OK y exactamente +2 usos"),
    Scn("T-REV-C6", s_rev_c6, _C6B, _S1, {"A": A("OK", "OK"), "B": A("OK", "CODE_INVALID")},
        {"A": ("T1", "R6"), "B": ("T2", "R6")},
        _post_v({"A": ["revoked", "active", 1], "B": ["revoked", None, 0]},
                lambda c, x: [_one(c, "SELECT status FROM class_join_codes WHERE id=%s", x.code), _live(c, x.org, x.PB), _uses(c, x)]),
        t1=lambda x, skip=(): RevokeCode(code=x.code, skip=skip),
        note="DA-5: R6 X serializa REVOKE_CODE y C6. A: C6 canjea y la revocacion llega despues; B: revocado antes -> CODE_INVALID"),
    Scn("T-MODE-4", s_rev_c6, _C6B, _S1, {"A": A("OK", "OK"), "B": A("OK", "CODE_INVALID")},
        {"A": ("T1", "R1"), "B": ("T2", "R1")},
        _post_v({"A": ["invite_only", "active"], "B": ["invite_only", None]},
                lambda c, x: [_one(c, "SELECT mode FROM organizations WHERE id=%s", x.org), _live(c, x.org, x.PB)]),
        t1=lambda x, skip=(): OrgUpdate(org=x.org, mode="invite_only", skip=skip),
        note="§7.2 paso 3 bajo R1 C: ORG_UPDATE(modo) toma R1 X. A: C6 (U1) crea y el cambio espera; B: invite_only antes -> "
             "CODE_INVALID (sin membresia)"),
    Scn("T-ORG-C6", s_rev_c6, _C6B, _S1, {"A": A("OK", "OK"), "B": A("OK", "CODE_INVALID")},
        {"A": ("T1", "R1"), "B": ("T2", "R1")},
        _post_v({"A": ["suspended", "active"], "B": ["suspended", None]},
                lambda c, x: [_one(c, "SELECT status FROM organizations WHERE id=%s", x.org), _live(c, x.org, x.PB)]),
        t1=_ORGS, note="DA-3: suspender la organizacion frente a C6 (U1); R1 serializa"),
    Scn("R-C6-AUTO-C8", s_c6_c8, lambda x: C6(profile=x.prof_S1, code=x.codeK1), _S1,
        {"A": A("OK", "ALREADY_PENDING"), "B": A("OK", "ALREADY_ENROLLED")}, {"A": ("T1", "R3"), "B": ("T2", "R3")}, p_c6_c8,
        t1=lambda x, skip=(): C8(student=x.S1, klass=x.K1, enrollment=x.E, skip=skip),
        note="U6 frente a C8: C6 no promueve (code_auto no activa una membresia pending); su respuesta es lo persistido en su instante"),
    Scn("R-C6-C8", s_c6_c8, lambda x: C6(profile=x.prof_S1, code=x.codeK3), _S1,
        {"A": A("OK", "OK"), "B": A("OK", "OK")}, {"A": ("T1", "R3"), "B": ("T2", "R3")}, p_c6_c8_k3,
        t1=lambda x, skip=(): C8(student=x.S1, klass=x.K1, enrollment=x.E, skip=skip),
        note="U4 frente a C8 que activa S1 (codigo de K3, code_auto). A: C6 primero -> fila U4, K3 pending y membership_status "
             "pending; C8 activa S1 y E de K1, K3 sigue pending. B: C8 primero -> C6 ve S1 active -> fila U7, K3 active"),
    Scn("R-C6-M1", s_c6_m1, lambda x: C6(profile=x.PB, code=x.code, new_id=x.NB), _S1,
        {"A": A("ALREADY_MEMBER", "OK"), "B": A("CREATED", "OK")}, {"A": ("T1", "R3"), "B": ("T2", "R3")},
        _post_v({"A": ["pending", "pending"], "B": ["active", "pending"]},
                lambda c, x: [_live(c, x.org, x.PB),
                              _one(c, "SELECT e.status FROM class_enrollments e JOIN memberships m ON m.id=e.student_membership_id "
                                      "WHERE e.class_id=%s AND m.user_id=%s", x.K1, x.PB)]),
        t1=lambda x, skip=(): M1(org=x.org, profile=x.PB, new_id=x.NM, skip=skip),
        note="K-2: la ranura (org, usuario) serializa M1 y C6 (A1/A7). A: C6 crea pending y M1 -> ALREADY_MEMBER (nunca activa); "
             "B: M1 crea active y C6 -> OK con inscripcion pending (code_with_approval)"),
    Scn("T-ACT-C6", s_act_c6, lambda x: C6(profile=x.prof_S1, code=x.code), _S1,
        {"A": A("OK", "CODE_INVALID"), "B": A("OK", "OK")}, {"A": ("T1", "R2"), "B": ("T2", "R2")},
        _post_v({"A": ["active", None], "B": ["active", "active"]},
                lambda c, x: [_one(c, "SELECT account_status FROM profiles WHERE id=%s", x.prof_S1), _K3e(c, x)]),
        t1=_B7, note="§7.2 paso 2 bajo R2 C: B7 activa el perfil con R2 X. A: C6 ve provisioned -> CODE_INVALID; B: B7 primero, "
                     "C6 ve perfil y S1 active -> U7 (inscripcion active en K3)"),
    # 4b, cierre: escenarios donde un unico bloqueo serializa, para que su omision cambie el RESULTADO (no solo el paso de espera)
    Scn("P-B7-C6", s_p_b7_c6, lambda x: C6(profile=x.prof_S1, code=x.code2, new_id=x.N2), _S1,
        {"A": A("OK", "CODE_INVALID"), "B": A("OK", "OK")}, {"A": ("T1", "R2"), "B": ("T2", "R2")}, p_p_b7_c6,
        t1=_B7, note="R2 del perfil es lo UNICO que comparten: B7 (organizacion A) frente a C6 con un codigo de la organizacion B. "
                     "A: C6 ve provisioned -> CODE_INVALID; B: B7 activa el perfil y C6 crea membresia pending en B (fila A1)"),
    Scn("T-ACT-B3", s_act_b3, lambda x: B3(org=x.org, student=x.S1, klass=x.K3, invitation=x.inv3), _S1,
        {"A": A("OK", "INVITATION_INVALID"), "B": A("OK", "OK")}, {"A": ("T1", "R3"), "B": ("T2", "R3")},
        _post_v({"A": ["pending", None], "B": ["accepted", "active"]},
                lambda c, x: [_one(c, "SELECT status FROM invitations WHERE id=%s", x.inv3), _K3e(c, x)]),
        t1=_B7, note="§11.2 paso 2 bajo R3 X: B3 exige S active. A: B3 ve S pending -> INVITATION_INVALID sin consumir la "
                     "invitacion; B: B7 activa S y B3 la acepta (inscripcion active en K3)"),
]


# --- v0.3.8 etapa 4c: capacidad por clase (docs/ENMIENDA_v038_4c.md E2, E3). T2 es siempre C6 de un actor nuevo PB (code_auto).
def _counted(c, K):
    return _one(c, "SELECT count(*) FROM class_enrollments WHERE class_id=%s AND status IN ('pending','active')", K)


def s_cap(extra=None, cap="last", pack=False):
    """K1 con la ULTIMA plaza (cap='last': seat_base = recuento + 1) o llena (cap='full'). pack: ademas un paquete active de 1
    plaza con seat_base = recuento (la unica plaza libre es la del paquete). extra(c, x): datos de T1."""
    def f(c):
        x = F.base(c); F.set_mode(c, x.org, "code_auto"); F.add_code(c, x)
        x.PB, x.NB = _newprof(c), F.U()
        if extra: extra(c, x)
        n = _counted(c, x.K1)
        c.execute("UPDATE classes SET seat_base=%s WHERE id=%s", (n + 1 if (cap == "last" and not pack) else n, x.K1))
        if pack:
            x.pack = F.U(); c.execute("INSERT INTO class_seat_packs (id, class_id, seats, status) VALUES (%s,%s,1,'active')", (x.pack, x.K1))
        x.base0 = n
        return x
    return f


_C6PB = lambda x: C6(profile=x.PB, code=x.code, new_id=x.NB)
_cap_read = lambda c, x: [_live(c, x.org, x.PB), _counted(c, x.K1)]


def _strict(want):
    """Post estricto: estado de PB y recuento; ademas, si el limite no bajo, recuento <= limite efectivo (ENMIENDA E2)."""
    def p(c, x, order, o1, o2):
        errs = _post_v(want, _cap_read)(c, x, order, o1, o2)
        lim = _one(c, "SELECT seat_base FROM classes WHERE id=%s", x.K1) + _one(
            c, "SELECT coalesce(sum(seats),0) FROM class_seat_packs WHERE class_id=%s AND status='active'", x.K1)
        if want.get("strict", True) and _counted(c, x.K1) > lim:
            errs.append(f"post: recuento {_counted(c, x.K1)} > limite {lim} sin que el limite bajara")
        return errs
    return p


def _x_inv(c, x):
    F.add_invitation(c, x)


def _x_b7(c, x):
    F.add_invitation(c, x); F.make_pending_activation(c, x)


EXTRA_V += [
    Scn("T-CAP-1", s_cap(lambda c, x: (setattr(x, "PA", _newprof(c)), setattr(x, "NA", F.U()))), _C6PB, _S1,
        {"A": A("ENTITLEMENT_LIMIT", "OK"), "B": A("OK", "ENTITLEMENT_LIMIT")}, {"A": ("T1", "R4K"), "B": ("T2", "R4K")},
        _strict({"A": ["active", None], "B": [None, None]}) if False else
        (lambda c, x, order, o1, o2: _strict({"A": ["active", x.base0 + 1], "B": [None, x.base0 + 1]})(c, x, order, o1, o2)),
        t1=lambda x, skip=(): C6(profile=x.PA, code=x.code, new_id=x.NA, skip=skip),
        note="4c E2: ultima plaza disputada por dos canjes (U1/U1); R4^2 X serializa; recuento = limite"),
    Scn("T-CAP-2", s_cap(), _C6PB, _S1, {"A": A("ENTITLEMENT_LIMIT", "OK"), "B": A("OK", "ENTITLEMENT_LIMIT")},
        {"A": ("T1", "R4K"), "B": ("T2", "R4K")},
        lambda c, x, order, o1, o2: _strict({"A": ["active", x.base0 + 1], "B": [None, x.base0 + 1]})(c, x, order, o1, o2),
        t1=lambda x, skip=(): C7(student=x.S2, klass=x.K1, skip=skip),
        note="4c E2: ultima plaza, C7 (profesor anade a S2) frente a C6"),
    Scn("T-CAP-3", s_cap(_x_inv), _C6PB, _S1, {"A": A("ENTITLEMENT_LIMIT", "OK"), "B": A("OK", "ENTITLEMENT_LIMIT")},
        {"A": ("T1", "R4K"), "B": ("T2", "R4K")},
        lambda c, x, order, o1, o2: _strict({"A": ["active", x.base0 + 1], "B": [None, x.base0 + 1]})(c, x, order, o1, o2) + (
            [] if _one(c, "SELECT status FROM invitations WHERE id=%s", x.inv) == {"A": "pending", "B": "accepted"}[order]
            else ["post: la invitacion se consumio sin plaza o no se consumio con plaza"]),
        t1=lambda x, skip=(): B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv, skip=skip),
        note="4c E2: ultima plaza, B3 frente a C6; sin plaza B3 no consume la invitacion"),
    Scn("T-CAP-4", s_cap(_x_b7), _C6PB, _S1, {"A": A("ENTITLEMENT_LIMIT", "OK"), "B": A("OK", "ENTITLEMENT_LIMIT")},
        {"A": ("T1", "R4K"), "B": ("T2", "R4K")},
        lambda c, x, order, o1, o2: _strict({"A": ["active", x.base0 + 1], "B": [None, x.base0 + 1]})(c, x, order, o1, o2) + (
            [] if _one(c, "SELECT account_status FROM profiles WHERE id=%s", x.prof_S1) == {"A": "provisioned", "B": "active"}[order]
            else ["post: B7 activo sin plaza o no activo con plaza"]),
        t1=lambda x, skip=(): B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv, skip=skip),
        note="4c E2: ultima plaza, activacion (B7) frente a C6; sin plaza B7 no activa nada (todo o nada)"),
    Scn("T-PACK-1", s_cap(cap="full"), _C6PB, _S1, {"A": A("OK", "ENTITLEMENT_LIMIT"), "B": A("OK", "OK")},
        {"A": ("T1", "R4K"), "B": ("T2", "R4K")},
        lambda c, x, order, o1, o2: _strict({"A": [None, x.base0], "B": ["active", x.base0 + 1]})(c, x, order, o1, o2),
        t1=lambda x, skip=(): AddSeats(klass=x.K1, seats=1, skip=skip),
        note="4c E3: comprar un paquete mientras alguien canjea con la clase llena. A: C6 primero -> sin plaza; B: el paquete "
             "primero -> C6 entra"),
    Scn("T-PACK-2", s_cap(pack=True), _C6PB, _S1, {"A": A("OK", "OK"), "B": A("OK", "ENTITLEMENT_LIMIT")},
        {"A": ("T1", "R4K"), "B": ("T2", "R4K")},
        lambda c, x, order, o1, o2: _post_v({"A": ["active", x.base0 + 1], "B": [None, x.base0]}, _cap_read)(c, x, order, o1, o2),
        t1=lambda x, skip=(): CancelSeats(pack=x.pack, skip=skip),
        note="4c E3 + respuesta 2: cancelar el paquete mientras alguien usa su plaza. A: C6 entra y la cancelacion deja la clase "
             "POR ENCIMA del limite (permitido; V11 limpia); B: cancelado antes -> sin plaza"),
]


# --- v0.3.8 etapa 4d: CON-38p/q (X6, DISENO_v038 §14; V-38P) y H26 bajo concurrencia (R4 X serializa C3, C4 y ARCHIVE).
def s38p(c):
    """Inscripcion active de S1 en K1 (activa) + turno reserved vigente de S1."""
    x = F.base(c)
    x.E = F.add_enrollment(c, x, x.S1, x.K1, "active")
    x.conv = F.add_conversation(c, x, x.S1); x.turn = F.add_turn(c, x.conv, "reserved")
    return x


def p38pq(what):
    def p(c, x, order, o1, o2):
        got = [_one(c, "SELECT anonymized_at IS NULL FROM memberships WHERE id=%s", x.S1),
               _one(c, "SELECT status FROM class_enrollments WHERE id=%s", x.E) if what == "p" else
               _one(c, "SELECT status FROM classes WHERE id=%s", x.K1),
               _one(c, "SELECT status FROM help_turns WHERE id=%s", x.turn)]
        want = [True, "removed" if what == "p" else "archived", "reserved"]
        return [] if got == want else [f"post: (S1 sin anonimizar, {'E' if what == 'p' else 'K1'}, turno)={got}, esperado {want}"]
    return p


def s_h26(arch):
    def f(c):
        x = F.base(c)
        if arch: c.execute("UPDATE classes SET status='archived' WHERE id=%s", (x.K1,))
        return x
    return f


EXTRA_V += [
    Scn("CON-38p", s38p, lambda x: Unenroll(student=x.S1, klass=x.K1, enrollment=x.E), lambda x: x.S1,
        {"A": A("DEFERRED(in_flight_turn)", "OK"), "B": A("DEFERRED(active_enrollment)", "OK")},
        {"A": ("T1", "R3"), "B": ("T2", "R3")}, p38pq("p"),
        note="X6/V-38P: con el turno vigente, retirar la inscripcion antes de E8a deja P1 = 0 y P2 (turno en vuelo) aplaza"),
    Scn("CON-38q", s38p, lambda x: ArchiveClass(teacher=x.P1, klass=x.K1), lambda x: x.S1,
        {"A": A("DEFERRED(in_flight_turn)", "OK"), "B": A("DEFERRED(active_enrollment)", "OK")},
        {"A": ("T1", "R4"), "B": ("T2", "R4")}, p38pq("q"),
        note="X6/V-38P: archivar la clase antes de E8a deja P1 = 0 (D-3) y P2 aplaza; R4 serializa E8a (C) y ARCHIVE (X)"),
    Scn("T-C4-ARCH", s_h26(False), lambda x: C4(new_teacher=x.PM, klass=x.K1), lambda x: x.S1,
        {"A": A("FORBIDDEN", "OK"), "B": A("OK", "OK")}, {"A": ("T1", "R4"), "B": ("T2", "R4")},
        lambda c, x, order, o1, o2: (lambda got, want: [] if got == want else [f"post: (estado, titular)={got}, esperado {want}"])(
            (_one(c, "SELECT status FROM classes WHERE id=%s", x.K1), str(_one(c, "SELECT teacher_membership_id FROM classes WHERE id=%s", x.K1))),
            {"A": ("active", str(x.PM)), "B": ("archived", str(x.PM))}[order]),
        t1=lambda x, skip=(): ArchiveClass(teacher=x.P1, klass=x.K1, skip=skip),
        note="4d H26: reasignar (C4) frente a archivar por el titular anterior. A: C4 primero -> P1 ya no es titular -> FORBIDDEN; "
             "B: archiva primero y C4 reasigna la clase archivada"),
    Scn("T-C3-ARCH", s_h26(True), lambda x: C3(teacher=x.P1, klass=x.K1), lambda x: x.S1,
        {"A": A("OK", "OK"), "B": A("INVALID_STATE_TRANSITION", "OK")}, {"A": ("T1", "R4"), "B": ("T2", "R4")},
        lambda c, x, order, o1, o2: (lambda got, want: [] if got == want else [f"post: K1={got}, esperado {want}"])(
            _one(c, "SELECT status FROM classes WHERE id=%s", x.K1), {"A": "archived", "B": "active"}[order]),
        t1=lambda x, skip=(): ArchiveClass(teacher=x.P1, klass=x.K1, skip=skip),
        note="4d H26: desarchivar (C3) frente a archivar con K1 archivada. A: C3 primero -> activa y ARCHIVE la vuelve a archivar; "
             "B: ARCHIVE primero -> INVALID_STATE_TRANSITION (sin OK vacio) y C3 la activa"),
]
for _s in EXTRA_V:
    if _s.id in ("CON-38p", "CON-38q"):
        _s.v5_relation_removed_after = ("B",)
EXTRA_V_BY_ID = {x.id: x for x in EXTRA_V}
MUT_V = {
    "MUT-REV-B7-R6": dict(name="MUT-REV-B7-R6", skip_t2=("R6",), required=["T-REV-B7"]),
    "MUT-REV-B3-R6": dict(name="MUT-REV-B3-R6", skip_t2=("R6",), required=["T-REV-B3"]),
    "MUT-ORG-B7": dict(name="MUT-ORG-B7", skip_t2=("R1",), required=["T-ORG-B7"]),
    # v0.3.8 etapa 4b (T2 = C6)
    # 4c: entre dos C6 del mismo codigo (misma clase) ya serializa R4^2 X, asi que T-USE-1/2 enmascaran la omision de R6; R6 X
    # sigue siendo lo unico que ordena REVOKE_CODE frente a C6 (T-REV-C6). Ver evidence/v038_etapa4c/LEEME.md.
    "MUT-USE": dict(name="MUT-USE", skip_t2=("R6",), required=["T-REV-C6"]),
    "MUT-MODE": dict(name="MUT-MODE", skip_t2=("R1",), required=["T-MODE-4", "T-ORG-C6"]),
    "MUT-C6-R3": dict(name="MUT-C6-R3", skip_t2=("R3",), required=["R-C6-AUTO-C8", "R-C6-C8"]),
    "MUT-C6-SLOT": dict(name="MUT-C6-SLOT", skip_t2=("R3S",), required=["R-C6-M1"]),
    "MUT-C6-R2": dict(name="MUT-C6-R2", skip_t2=("R2",), required=["T-ACT-C6", "P-B7-C6"]),
    "MUT-B3-R3": dict(name="MUT-B3-R3", skip_t2=("R3",), required=["T-ACT-B3"]),
    # v0.3.8 4c: C6 (T2) sin la clave de capacidad
    # v0.3.8 4d: E8a (T1) sin R3 / sin R4 frente a la retirada / el archivado; C3 y C4 (T2) sin R4
    "MUT-38P-R3": dict(name="MUT-38P-R3", skip=("R3",), required=["CON-38p"]),
    "MUT-38Q-R4": dict(name="MUT-38Q-R4", skip=("R4",), required=["CON-38q"]),
    "MUT-H26-R4": dict(name="MUT-H26-R4", skip_t2=("R4",), required=["T-C4-ARCH", "T-C3-ARCH"]),
    "MUT-CAP-R4K": dict(name="MUT-CAP-R4K", skip_t2=("R4K",), required=["T-CAP-1", "T-CAP-2", "T-CAP-3", "T-CAP-4", "T-PACK-1",
                                                                         "T-PACK-2"]),
}
