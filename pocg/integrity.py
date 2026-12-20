"""v0.3.7 (docs/DECISIONES_v037.md): pruebas deterministas SECUENCIALES de reinscripcion, idempotencia, relaciones entre entidades
(multi-tenant) y TURN_END sobre turnos vencidos. Criterio V-I.

Cada caso: prepara el estado con la conexion de datos (sin guardia), ejecuta una SECUENCIA de operaciones reales con la guardia
activa (sesion del Rig) y comprueba, paso a paso, el resultado devuelto, la ausencia de SQLSTATE, el estado final de las filas
afectadas y las invariantes V1-V9 de las organizaciones implicadas. No basta con que no haya excepcion: un resultado OK (o de
exito) con un estado final que no lo respalda es un fallo ('resultado OK enganoso')."""
import traceback
from . import fixtures as F, verify
from .harness import PASS, FAIL, INCONCLUSIVE
from .ops import C1, C3, C4, ArchiveClass, C6, C7, C8, B3, B7, F1, M1, Unenroll, TurnTerminator, j_expire_batch, RevokeInvitation, OrgUpdate, RevokeCode, AddSeats, CancelSeats, CancelPending, B5


def _one(c, sql, *a):
    r = c.execute(sql, a).fetchone()
    return r[0] if r else None


def _enr(c, K, S):
    return _one(c, "SELECT status FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", K, S)


def _nenr(c, S):
    return _one(c, "SELECT count(*) FROM class_enrollments WHERE student_membership_id=%s", S)


def _use(c, code):
    return _one(c, "SELECT use_count FROM class_join_codes WHERE id=%s", code)


def _inv(c, inv):
    return _one(c, "SELECT status FROM invitations WHERE id=%s", inv)


def _world(c, e=None, code=False, inv=False, b7=False, org_b=False):
    """Base (fixtures.base) + opcionalmente inscripcion (S1,K1) en estado e, codigo de K1, invitacion (K1,S1), activacion
    pendiente de S1 (B7) y una segunda organizacion B con profesor TB, clase KB y estudiante SB (todas activas)."""
    x = F.base(c)
    x.E = None
    if e:
        x.E = F.add_enrollment(c, x, x.S1, x.K1, e)
        if e == "removed":
            c.execute("UPDATE class_enrollments SET removed_at=now() - interval '1 day', removal_reason='manual' WHERE id=%s", (x.E,))
    if code: F.add_code(c, x)
    if inv: F.add_invitation(c, x)
    if b7:
        F.make_pending_activation(c, x)
    if org_b:
        x.orgB, x.TB, x.KB, x.SB, x.TBa, x.prof_SB = F.U(), F.U(), F.U(), F.U(), F.U(), F.U()
        c.execute("INSERT INTO organizations VALUES (%s,'active')", (x.orgB,))
        c.execute("INSERT INTO profiles VALUES (%s,'active')", (x.prof_SB,))
        c.execute("INSERT INTO memberships (id, organization_id, role, status) VALUES (%s,%s,'teacher','active')", (x.TB, x.orgB))
        c.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'student','active')",
                  (x.SB, x.orgB, x.prof_SB))
        c.execute("INSERT INTO classes VALUES (%s,%s,%s,'active')", (x.KB, x.orgB, x.TB))
        c.execute("INSERT INTO assignments VALUES (%s,%s,'published')", (x.TBa, x.KB))
    x.NEW = F.U()
    return x


# ------------------------------------------------------------------ casos
# Cada caso: (id, defecto que detecta, setup(c) -> x, pasos(x) -> [(operacion, resultado_esperado)], comprobaciones(c, x) ->
# lista de (descripcion, obtenido, esperado)). Las comprobaciones se evaluan DESPUES de todos los pasos.
CASES = []


def case(cid, defect, setup, steps, checks, inject=None, expect_v=None):
    """inject(x) -> [(sql, params, tabla, filas)]: corrupcion previa inyectada con pocg_inject (DR6-3b) DESPUES de confirmar el
    setup. expect_v: {invariante: n} que el caso deja A PROPOSITO (la corrupcion previa no se repara); el resto debe ser 0."""
    CASES.append(dict(id=cid, defect=defect, setup=setup, steps=steps, checks=checks, inject=inject, expect_v=expect_v or {}))


# --- 1. reinscripcion e idempotencia (H1-H6, D1-D4, D6)
case("I-C6-removed", "H1/D1", lambda c: _world(c, "removed", code=True),
     lambda x: [(C6(student=x.S1, klass=x.K1, code=x.code), "REACTIVATED_PENDING"),
                (C6(student=x.S1, klass=x.K1, code=x.code), "ALREADY_PENDING")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "pending"), ("usos", _use(c, x.code), 1), ("filas", _nenr(c, x.S1), 1)])
case("I-C6-active", "D1 idempotencia", lambda c: _world(c, "active", code=True),
     lambda x: [(C6(student=x.S1, klass=x.K1, code=x.code), "ALREADY_ENROLLED")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "active"), ("usos", _use(c, x.code), 0)])
case("I-C6-none", "D1 creacion + idempotencia", lambda c: _world(c, None, code=True),
     lambda x: [(C6(student=x.S1, klass=x.K1, code=x.code), "OK"), (C6(student=x.S1, klass=x.K1, code=x.code), "ALREADY_PENDING")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "pending"), ("usos", _use(c, x.code), 1)])
case("I-C7-removed", "H2/D2", lambda c: _world(c, "removed"),
     lambda x: [(C7(student=x.S1, klass=x.K1), "REACTIVATED"), (C7(student=x.S1, klass=x.K1), "ALREADY_ENROLLED")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "active"), ("filas", _nenr(c, x.S1), 1),
                   ("misma fila", str(_one(c, "SELECT id FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", x.K1, x.S1)), str(x.E))])
case("I-C7-pending", "D2 (pending no se reactiva)", lambda c: _world(c, "pending"),
     lambda x: [(C7(student=x.S1, klass=x.K1), "ALREADY_PENDING")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "pending")])
case("I-C7-none", "creacion + idempotencia", lambda c: _world(c, None),
     lambda x: [(C7(student=x.S1, klass=x.K1), "OK"), (C7(student=x.S1, klass=x.K1), "ALREADY_ENROLLED")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "active"), ("filas", _nenr(c, x.S1), 1)])
case("I-B3-removed", "H3/D3", lambda c: _world(c, "removed", inv=True),
     lambda x: [(B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv), "REACTIVATED"),
                (B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv), "INVITATION_INVALID")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "active"), ("invitacion", _inv(c, x.inv), "accepted")])
case("I-B3-pending", "D3 promocion", lambda c: _world(c, "pending", inv=True),
     lambda x: [(B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv), "PROMOTED")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "active"), ("invitacion", _inv(c, x.inv), "accepted")])
case("I-B3-active", "D3 ya activa", lambda c: _world(c, "active", inv=True),
     lambda x: [(B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv), "ALREADY_ENROLLED")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "active"), ("invitacion", _inv(c, x.inv), "accepted")])
case("I-B7-removed", "H4/D3", lambda c: _world(c, "removed", inv=True, b7=True),
     lambda x: [(B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv), "REACTIVATED")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "active"), ("invitacion", _inv(c, x.inv), "accepted"),
                   ("membresia", _one(c, "SELECT status FROM memberships WHERE id=%s", x.S1), "active"),
                   ("perfil", _one(c, "SELECT account_status FROM profiles WHERE id=%s", x.prof_S1), "active")])
case("I-B7-pending", "D3 promocion", lambda c: _world(c, "pending", inv=True, b7=True),
     lambda x: [(B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv), "PROMOTED")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "active")])
case("I-M1-enr-removed", "H5/D4", lambda c: _world(c, "removed"),
     lambda x: [(M1(org=x.org, profile=x.prof_S1, new_id=x.NEW, klass=x.K1), "ALREADY_MEMBER/REACTIVATED"),
                (M1(org=x.org, profile=x.prof_S1, new_id=F.U(), klass=x.K1), "ALREADY_MEMBER/ALREADY_ENROLLED")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "active"), ("filas", _nenr(c, x.S1), 1)])
case("I-M1-member-klass", "H6/D4", lambda c: _world(c, None),
     lambda x: [(M1(org=x.org, profile=x.prof_S1, new_id=x.NEW, klass=x.K1), "ALREADY_MEMBER/CREATED")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "active")])
case("I-M1-reactivate-both", "H5/D4", lambda c: (lambda x: (c.execute("UPDATE memberships SET status='removed' WHERE id=%s", (x.S1,)), x)[1])(_world(c, "removed")),
     lambda x: [(M1(org=x.org, profile=x.prof_S1, new_id=x.NEW, klass=x.K1), "REACTIVATED/REACTIVATED")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "active"), ("membresia", _one(c, "SELECT status FROM memberships WHERE id=%s", x.S1), "active")])
case("I-M1-enroll-pending", "D4 (enroll_status pending)", lambda c: _world(c, "removed"),
     lambda x: [(M1(org=x.org, profile=x.prof_S1, new_id=x.NEW, klass=x.K1, enroll_status="pending"), "ALREADY_MEMBER/REACTIVATED"),
                (M1(org=x.org, profile=x.prof_S1, new_id=F.U(), klass=x.K1, enroll_status="pending"), "ALREADY_MEMBER/ALREADY_PENDING")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "pending")])
case("I-D6-history", "D6 (la reactivacion conserva la ultima retirada)", lambda c: _world(c, "removed"),
     lambda x: [(C7(student=x.S1, klass=x.K1), "REACTIVATED")],
     lambda c, x: [("removal_reason conservado", _one(c, "SELECT removal_reason FROM class_enrollments WHERE id=%s", x.E), "manual"),
                   ("removed_at conservado", _one(c, "SELECT removed_at IS NOT NULL FROM class_enrollments WHERE id=%s", x.E), True)])
case("I-UN-cycle", "H17/D7", lambda c: _world(c, "active"),
     lambda x: [(Unenroll(student=x.S1, klass=x.K1, enrollment=x.E), "OK"),
                (Unenroll(student=x.S1, klass=x.K1, enrollment=x.E), "INVALID_STATE_TRANSITION"),
                (C7(student=x.S1, klass=x.K1), "REACTIVATED"), (Unenroll(student=x.S1, klass=x.K1, enrollment=x.E), "OK")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "removed"), ("filas", _nenr(c, x.S1), 1)])
case("I-UN-missing", "H17/D7", lambda c: _world(c, None),
     lambda x: [(Unenroll(student=x.S1, klass=x.K1, enrollment=F.U()), "NOT_FOUND")],
     lambda c, x: [("filas", _nenr(c, x.S1), 0)])

# --- 2. relaciones entre entidades y aislamiento multi-tenant (H7-H11, H15, H16, H18)
case("N-C6-code-other-class", "H7", lambda c: (lambda x: (F.add_code(c, x, x.K3), x)[1])(_world(c, None)),
     lambda x: [(C6(student=x.S1, klass=x.K1, code=x.code), "CODE_INVALID")],
     lambda c, x: [("inscripciones", _nenr(c, x.S1), 0), ("usos", _use(c, x.code), 0)])
case("N-C6-code-other-org", "H7", lambda c: (lambda x: (F.add_code(c, x, x.KB), x)[1])(_world(c, None, org_b=True)),
     lambda x: [(C6(student=x.S1, klass=x.K1, code=x.code), "CODE_INVALID"), (C6(student=x.S1, klass=x.KB, code=x.code), "CODE_INVALID")],
     lambda c, x: [("inscripciones", _nenr(c, x.S1), 0), ("usos", _use(c, x.code), 0)])
case("N-C6-student-other-org", "H7", lambda c: _world(c, None, code=True, org_b=True),
     lambda x: [(C6(student=x.SB, klass=x.K1, code=x.code), "CODE_INVALID")],
     lambda c, x: [("inscripciones", _nenr(c, x.SB), 0), ("usos", _use(c, x.code), 0)])
case("N-C7-other-org", "H8", lambda c: _world(c, None, org_b=True),
     lambda x: [(C7(student=x.SB, klass=x.K1), "NOT_FOUND"), (C7(student=x.S1, klass=x.KB), "NOT_FOUND")],
     lambda c, x: [("inscripciones SB", _nenr(c, x.SB), 0), ("inscripciones S1", _nenr(c, x.S1), 0)])
case("N-C7-teacher", "H8 (rol)", lambda c: _world(c, None),
     lambda x: [(C7(student=x.P1, klass=x.K1), "NOT_FOUND")],
     lambda c, x: [("inscripciones", _nenr(c, x.P1), 0)])
case("N-B3-inv-other-class", "H9", lambda c: (lambda x: (F.add_invitation(c, x, x.K3, x.S1), x)[1])(_world(c, None)),
     lambda x: [(B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv), "INVITATION_INVALID")],
     lambda c, x: [("inscripciones", _nenr(c, x.S1), 0), ("invitacion", _inv(c, x.inv), "pending")])
case("N-B3-inv-other-student", "H9", lambda c: (lambda x: (F.add_invitation(c, x, x.K1, x.S2), x)[1])(_world(c, None)),
     lambda x: [(B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv), "INVITATION_INVALID")],
     lambda c, x: [("inscripciones", _nenr(c, x.S1), 0), ("invitacion", _inv(c, x.inv), "pending")])
case("N-B3-org-other", "H9", lambda c: _world(c, None, inv=True, org_b=True),
     lambda x: [(B3(org=x.orgB, student=x.S1, klass=x.K1, invitation=x.inv), "INVITATION_INVALID")],
     lambda c, x: [("inscripciones", _nenr(c, x.S1), 0), ("invitacion", _inv(c, x.inv), "pending")])
case("N-B3-cross-org-class", "H9", lambda c: (lambda x: (F.add_invitation(c, x, x.KB, x.S1), x)[1])(_world(c, None, org_b=True)),
     lambda x: [(B3(org=x.orgB, student=x.S1, klass=x.KB, invitation=x.inv), "INVITATION_INVALID")],
     lambda c, x: [("inscripciones", _nenr(c, x.S1), 0), ("invitacion", _inv(c, x.inv), "pending")])
case("N-B7-profile-other", "H10", lambda c: _world(c, None, inv=True, b7=True),
     lambda x: [(B7(profile=x.prof_P1, student=x.S1, klass=x.K1, invitation=x.inv), "INVITATION_INVALID")],
     lambda c, x: [("perfil ajeno intacto", _one(c, "SELECT account_status FROM profiles WHERE id=%s", x.prof_P1), "active"),
                   ("membresia", _one(c, "SELECT status FROM memberships WHERE id=%s", x.S1), "pending"), ("inscripciones", _nenr(c, x.S1), 0)])
case("N-B7-inv-other-class", "H10", lambda c: (lambda x: (F.add_invitation(c, x, x.K3, x.S1), x)[1])(_world(c, None, b7=True)),
     lambda x: [(B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv), "INVITATION_INVALID")],
     lambda c, x: [("inscripciones", _nenr(c, x.S1), 0), ("perfil", _one(c, "SELECT account_status FROM profiles WHERE id=%s", x.prof_S1), "provisioned")])
case("N-B7-inv-other-student", "H10", lambda c: (lambda x: (F.add_invitation(c, x, x.K1, x.S2), x)[1])(_world(c, None, b7=True)),
     lambda x: [(B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv), "INVITATION_INVALID")],
     lambda c, x: [("inscripciones", _nenr(c, x.S1), 0)])
case("N-B7-class-other-org", "H10", lambda c: (lambda x: (F.add_invitation(c, x, x.KB, x.S1), x)[1])(_world(c, None, b7=True, org_b=True)),
     lambda x: [(B7(profile=x.prof_S1, student=x.S1, klass=x.KB, invitation=x.inv), "INVITATION_INVALID")],
     lambda c, x: [("inscripciones", _nenr(c, x.S1), 0)])
case("N-C8-other-student", "H15", lambda c: (lambda x: (setattr(x, "E2", F.add_enrollment(c, x, x.S2, x.K1, "pending")), x)[1])(_world(c, None)),
     lambda x: [(C8(student=x.S1, klass=x.K1, enrollment=x.E2), "NOT_FOUND")],
     lambda c, x: [("inscripcion ajena", _enr(c, x.K1, x.S2), "pending")])
case("N-C8-other-class", "H15", lambda c: (lambda x: (setattr(x, "E2", F.add_enrollment(c, x, x.S1, x.K3, "pending")), x)[1])(_world(c, None)),
     lambda x: [(C8(student=x.S1, klass=x.K1, enrollment=x.E2), "NOT_FOUND")],
     lambda c, x: [("inscripcion de otra clase", _enr(c, x.K3, x.S1), "pending")])
case("N-C8-other-org", "H15", lambda c: (lambda x: (setattr(x, "E2", F.add_enrollment(c, x, x.SB, x.KB, "pending")), x)[1])(_world(c, None, org_b=True)),
     lambda x: [(C8(student=x.S1, klass=x.K1, enrollment=x.E2), "NOT_FOUND")],
     lambda c, x: [("inscripcion de otra org", _enr(c, x.KB, x.SB), "pending")])
case("N-UN-other-student", "H16", lambda c: (lambda x: (setattr(x, "E2", F.add_enrollment(c, x, x.S2, x.K1, "active")), x)[1])(_world(c, None)),
     lambda x: [(Unenroll(student=x.S1, klass=x.K1, enrollment=x.E2), "NOT_FOUND")],
     lambda c, x: [("inscripcion ajena", _enr(c, x.K1, x.S2), "active")])
case("N-UN-other-class", "H16", lambda c: (lambda x: (setattr(x, "E2", F.add_enrollment(c, x, x.S1, x.K3, "active")), x)[1])(_world(c, None)),
     lambda x: [(Unenroll(student=x.S1, klass=x.K1, enrollment=x.E2), "NOT_FOUND")],
     lambda c, x: [("inscripcion de otra clase", _enr(c, x.K3, x.S1), "active")])
case("N-UN-other-org", "H16", lambda c: (lambda x: (setattr(x, "E2", F.add_enrollment(c, x, x.SB, x.KB, "active")), x)[1])(_world(c, None, org_b=True)),
     lambda x: [(Unenroll(student=x.S1, klass=x.K1, enrollment=x.E2), "NOT_FOUND")],
     lambda c, x: [("inscripcion de otra org", _enr(c, x.KB, x.SB), "active")])


def _turns(c, S):
    return _one(c, "SELECT count(*) FROM help_turns h JOIN conversations v ON v.id=h.conversation_id WHERE v.student_membership_id=%s", S)


case("N-F1-asg-other-class", "H18", lambda c: (lambda x: (setattr(x, "E", F.add_enrollment(c, x, x.S1, x.K1, "active")),
                                                          setattr(x, "T3", F.U()),
                                                          c.execute("INSERT INTO assignments VALUES (%s,%s,'published')", (x.T3, x.K3)), x)[3])(_world(c, None)),
     lambda x: [(F1(org=x.org, student=x.S1, klass=x.K1, assignment=x.T3, enrollment=x.E), "NOT_FOUND")],
     lambda c, x: [("turnos", _turns(c, x.S1), 0)])
case("N-F1-org-other", "H18", lambda c: (lambda x: (setattr(x, "E", F.add_enrollment(c, x, x.S1, x.K1, "active")), x)[1])(_world(c, None, org_b=True)),
     lambda x: [(F1(org=x.orgB, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=x.E), "NOT_FOUND")],
     lambda c, x: [("turnos", _turns(c, x.S1), 0)])
case("N-F1-enr-other-class", "H18", lambda c: (lambda x: (setattr(x, "E", F.add_enrollment(c, x, x.S1, x.K3, "active")), x)[1])(_world(c, None)),
     lambda x: [(F1(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=x.E), "NOT_FOUND")],
     lambda c, x: [("turnos", _turns(c, x.S1), 0)])
case("N-F1-enr-other-student", "H18", lambda c: (lambda x: (setattr(x, "E", F.add_enrollment(c, x, x.S2, x.K1, "active")), x)[1])(_world(c, None)),
     lambda x: [(F1(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=x.E), "NOT_FOUND")],
     lambda c, x: [("turnos", _turns(c, x.S1), 0)])
case("N-F1-asg-other-org", "H18", lambda c: (lambda x: (setattr(x, "E", F.add_enrollment(c, x, x.S1, x.K1, "active")), x)[1])(_world(c, None, org_b=True)),
     lambda x: [(F1(org=x.org, student=x.S1, klass=x.K1, assignment=x.TBa, enrollment=x.E), "NOT_FOUND")],
     lambda c, x: [("turnos", _turns(c, x.S1), 0)])
case("P-F1-valid", "control positivo de H18", lambda c: (lambda x: (setattr(x, "E", F.add_enrollment(c, x, x.S1, x.K1, "active")), x)[1])(_world(c, None)),
     lambda x: [(F1(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=x.E), "OK")],
     lambda c, x: [("turnos", _turns(c, x.S1), 1)])

# --- 3. M1: rol, estado y perfil (H11, D5)
def _pending_profile(c):
    x = _world(c, None)
    x.pp = F.U(); c.execute("INSERT INTO profiles VALUES (%s,'provisioned')", (x.pp,))
    return x


case("N-M1-active-pending-profile", "H11/D5", _pending_profile,
     lambda x: [(M1(org=x.org, profile=x.pp, new_id=x.NEW, target_status="active"), "PROFILE_INVALID")],
     lambda c, x: [("membresias", _one(c, "SELECT count(*) FROM memberships WHERE user_id=%s", x.pp), 0)])
case("P-M1-B5-pending", "v0.3.8 §11.1: alta pending con perfil provisioned (B5); control positivo", _pending_profile,
     lambda x: [(M1(org=x.org, profile=x.pp, new_id=x.NEW, target_status="pending"), "CREATED"),
                (M1(org=x.org, profile=x.pp, new_id=F.U(), target_status="pending"), "ALREADY_MEMBER")],
     lambda c, x: [("membresia", _one(c, "SELECT status FROM memberships WHERE user_id=%s", x.pp), "pending")])
case("N-M1-target-suspended", "v0.3.8 §11.1: target solo active o pending (antes D5: suspended para perfil pending)",
     lambda c: _world(c, None),
     lambda x: [(M1(org=x.org, profile=x.prof_P1, new_id=x.NEW, role="teacher", target_status="suspended"), "VALIDATION_FAILED")],
     lambda c, x: [("membresia", _one(c, "SELECT status FROM memberships WHERE id=%s", x.P1), "active")])
case("N-M1-target-removed", "H11/D5", lambda c: (lambda x: (setattr(x, "pf", F.U()), c.execute("INSERT INTO profiles VALUES (%s,'active')", (x.pf,)), x)[2])(_world(c, None)),
     lambda x: [(M1(org=x.org, profile=x.pf, new_id=x.NEW, target_status="removed"), "VALIDATION_FAILED")],
     lambda c, x: [("membresias", _one(c, "SELECT count(*) FROM memberships WHERE user_id=%s", x.pf), 0)])
case("N-M1-klass-teacher-role", "H11/D5", lambda c: (lambda x: (setattr(x, "pf", F.U()), c.execute("INSERT INTO profiles VALUES (%s,'active')", (x.pf,)), x)[2])(_world(c, None)),
     lambda x: [(M1(org=x.org, profile=x.pf, new_id=x.NEW, role="teacher", klass=x.K1), "VALIDATION_FAILED")],
     lambda c, x: [("membresias", _one(c, "SELECT count(*) FROM memberships WHERE user_id=%s", x.pf), 0)])
# v0.3.8 etapa 4c (R-1, ENMIENDA E1): sin ROLE_MISMATCH; la viva de OTRO rol no cuenta y se crea la del rol pedido
case("R1-M1-other-role-active", "R-1: profesor activo recibe ademas una membresia de estudiante", lambda c: _world(c, None),
     lambda x: [(M1(org=x.org, profile=x.prof_P1, new_id=x.NEW, role="student", klass=x.K1), "CREATED/CREATED")],
     lambda c, x: [("profesor intacto", _one(c, "SELECT status||'/'||role FROM memberships WHERE id=%s", x.P1), "active/teacher"),
                   ("estudiante nueva", _one(c, "SELECT status||'/'||role FROM memberships WHERE id=%s", x.NEW), "active/student"),
                   ("inscripcion de la nueva", _nenr(c, x.NEW), 1), ("inscripciones del profesor", _nenr(c, x.P1), 0)])
case("R1-M1-other-role-removed", "R-1: profesor retirado; la de estudiante es independiente",
     lambda c: (lambda x: (c.execute("UPDATE memberships SET status='removed' WHERE id=%s", (x.P1,)), x)[1])(_world(c, None)),
     lambda x: [(M1(org=x.org, profile=x.prof_P1, new_id=x.NEW, role="student", klass=x.K1), "CREATED/CREATED")],
     lambda c, x: [("profesor", _one(c, "SELECT status||'/'||role FROM memberships WHERE id=%s", x.P1), "removed/teacher"),
                   ("estudiante nueva", _one(c, "SELECT status||'/'||role FROM memberships WHERE id=%s", x.NEW), "active/student")])
case("R1-M1-same-role-idem", "R-1: segunda alta del MISMO rol -> ALREADY_MEMBER (la ranura y el indice siguen por rol)",
     lambda c: _world(c, None),
     lambda x: [(M1(org=x.org, profile=x.prof_P1, new_id=x.NEW, role="teacher"), "ALREADY_MEMBER")],
     lambda c, x: [("membresias del perfil", _one(c, "SELECT count(*) FROM memberships WHERE user_id=%s", x.prof_P1), 1)])
case("N-M1-klass-other-org", "H11", lambda c: _world(c, None, org_b=True),
     lambda x: [(M1(org=x.org, profile=x.prof_S1, new_id=x.NEW, klass=x.KB), "CLASS_INVALID")],
     lambda c, x: [("inscripciones", _nenr(c, x.S1), 0)])


# --- 4. TURN_END frente a turnos vencidos (H12, regla de F5)
def _turn(c, expires):
    x = _world(c, None)
    x.cv = F.add_conversation(c, x, x.S1)
    x.t = F.add_turn(c, x.cv, "reserved", expires)
    return x


case("T-TE-expired", "H12", lambda c: _turn(c, "now() - interval '1 second'"),
     lambda x: [(TurnTerminator(conversation=x.cv, turn=x.t), "TURN_EXPIRED")],
     lambda c, x: [("turno", _one(c, "SELECT status FROM help_turns WHERE id=%s", x.t), "reserved")])
case("T-TE-valid", "H12 (control positivo)", lambda c: _turn(c, "now() + interval '10 minutes'"),
     lambda x: [(TurnTerminator(conversation=x.cv, turn=x.t), "OK"), (TurnTerminator(conversation=x.cv, turn=x.t), "ALREADY_COMMITTED")],
     lambda c, x: [("turno", _one(c, "SELECT status FROM help_turns WHERE id=%s", x.t), "committed")])
case("T-TE-other-conv", "H12 (relacion turno-conversacion)",
     lambda c: (lambda x: (setattr(x, "cv2", F.add_conversation(c, x, x.S2)), x)[1])(_turn(c, "now() + interval '10 minutes'")),
     lambda x: [(TurnTerminator(conversation=x.cv2, turn=x.t), "NOT_FOUND")],
     lambda c, x: [("turno", _one(c, "SELECT status FROM help_turns WHERE id=%s", x.t), "reserved")])



# --- v0.3.8 etapa 3: modelo de estados X1 y V13 (docs/DISENO_v038.md §6.3, §10, §11.1). Los identificadores B7-n, C8-n son los
# de las matrices del diseno. Las filas de vencimiento/revocacion (DA-2), organizacion (DA-3) y capacidad son de la etapa 4.
def _st(c, m):
    return _one(c, "SELECT status FROM memberships WHERE id=%s", m)


def _pf(c, p):
    return _one(c, "SELECT account_status FROM profiles WHERE id=%s", p)


def _op(x, op):
    """Guarda la operacion en x para comprobar despues su motivo interno (self.reason)."""
    x.op = op
    return op


def _other_in_b(status):
    def f(c):
        x = _world(c, None, inv=True, b7=True, org_b=True)
        x.OTHER = F.U()
        if status == "pending":
            c.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'teacher','pending')",
                      (x.OTHER, x.orgB, x.prof_S1))
        return x
    return f


_INJ_OTHER = lambda st: (lambda x: [("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'teacher',%s)",
                                     (x.OTHER, x.orgB, x.prof_S1, st), "memberships", 1)])
_INJ_S1 = lambda st: (lambda x: [("UPDATE memberships SET status=%s WHERE id=%s", (st, x.S1), "memberships", 1)])
_B7 = lambda x: _op(x, B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv))
_NO_WRITES_B7 = lambda c, x: [("perfil", _pf(c, x.prof_S1), "provisioned"), ("invitacion", _inv(c, x.inv), "pending"),
                              ("inscripciones", _nenr(c, x.S1), 0)]

case("I-B7-1", "v0.3.8 B7-1: activacion completa", lambda c: _world(c, None, inv=True, b7=True),
     lambda x: [(_B7(x), "OK")],
     lambda c, x: [("perfil", _pf(c, x.prof_S1), "active"), ("membresia", _st(c, x.S1), "active"),
                   ("inscripcion", _enr(c, x.K1, x.S1), "active"), ("invitacion", _inv(c, x.inv), "accepted")])
case("I-B7-4", "v0.3.8 B7-4: otra membresia pending del usuario no se toca", _other_in_b("pending"),
     lambda x: [(_B7(x), "OK")],
     lambda c, x: [("perfil", _pf(c, x.prof_S1), "active"), ("otra membresia", _st(c, x.OTHER), "pending")])
case("N-B7-16", "v0.3.8 B7-16: perfil active -> not_pending_activation",
     lambda c: (lambda x: (c.execute("UPDATE memberships SET status='pending' WHERE id=%s", (x.S1,)), x)[1])(_world(c, None, inv=True)),
     lambda x: [(_B7(x), "INVITATION_INVALID")],
     lambda c, x: [("motivo", x.op.reason, "not_pending_activation"), ("membresia", _st(c, x.S1), "pending"),
                   ("invitacion", _inv(c, x.inv), "pending")])
case("N-B7-17b", "v0.3.8 B7-17b: S anonimizada (fuera de V13) -> not_pending_activation",
     lambda c: (lambda x: (c.execute("UPDATE memberships SET status='removed', anonymized_at=now() WHERE id=%s", (x.S1,)), x)[1])(
         _world(c, None, inv=True, b7=True)),
     lambda x: [(_B7(x), "INVITATION_INVALID")],
     lambda c, x: [("motivo", x.op.reason, "not_pending_activation")] + _NO_WRITES_B7(c, x))
for _st20 in ("active", "suspended", "removed"):
    case(f"N-B7-20-{_st20}", f"v0.3.8 B7-20: S {_st20} sin anonimizar con P provisioned (corrupcion previa) -> INTERNAL",
         lambda c: _world(c, None, inv=True, b7=True), lambda x: [(_B7(x), "INTERNAL")],
         lambda c, x: [("motivo", x.op.reason, "integrity_v13")] + _NO_WRITES_B7(c, x),
         inject=_INJ_S1(_st20), expect_v={"V13": 1})
case("N-B7-21", "v0.3.8 B7-21: S pending con inscripcion active (V14) -> INTERNAL",
     lambda c: _world(c, None, inv=True, b7=True), lambda x: [(_B7(x), "INTERNAL")],
     lambda c, x: [("motivo", x.op.reason, "integrity_v14"), ("perfil", _pf(c, x.prof_S1), "provisioned"),
                   ("invitacion", _inv(c, x.inv), "pending")],
     # 4c: la V14 previa solo se crea por inyeccion (T-V14 permanente, ENMIENDA E5)
     inject=lambda x: [("INSERT INTO class_enrollments (id, class_id, student_membership_id, status) VALUES (%s,%s,%s,'active')",
                        (F.U(), x.K1, x.S1), "class_enrollments", 1)],
     expect_v={"V14": 1})
for _cid, _st23 in (("N-B7-23", "active"), ("N-B7-24", "suspended")):
    case(_cid, f"v0.3.8 {_cid[2:]}: otra membresia {_st23} del usuario (corrupcion previa) -> INTERNAL; B7 detecta, no repara",
         _other_in_b(None), lambda x: [(_B7(x), "INTERNAL")],
         lambda c, x: [("motivo", x.op.reason, "integrity_v13"), ("membresia", _st(c, x.S1), "pending")] + _NO_WRITES_B7(c, x),
         inject=_INJ_OTHER(_st23), expect_v={"V13": 1})

_S1_PENDING = lambda c, x: (c.execute("UPDATE memberships SET status='pending' WHERE id=%s", (x.S1,)), x)[1]
case("I-C8-2", "v0.3.8 C8-2 (DA-1): S pending + perfil active -> OK y activa S",
     lambda c: (lambda x: (setattr(x, "E2", F.add_enrollment(c, x, x.S1, x.K1, "pending")), _S1_PENDING(c, x))[1])(_world(c, None)),
     lambda x: [(C8(student=x.S1, klass=x.K1, enrollment=x.E2), "OK")],
     lambda c, x: [("membresia", _st(c, x.S1), "active"), ("inscripcion", _enr(c, x.K1, x.S1), "active")])
case("N-C8-3", "v0.3.8 C8-3 (DA-1): S pending + perfil provisioned -> INVALID_STATE_TRANSITION",
     lambda c: (lambda x: (setattr(x, "E2", F.add_enrollment(c, x, x.S1, x.K1, "pending")), x)[1])(_world(c, None, b7=True)),
     lambda x: [(_op(x, C8(student=x.S1, klass=x.K1, enrollment=x.E2)), "INVALID_STATE_TRANSITION")],
     lambda c, x: [("motivo", x.op.reason, "profile_not_active"), ("membresia", _st(c, x.S1), "pending"),
                   ("inscripcion", _enr(c, x.K1, x.S1), "pending"), ("perfil", _pf(c, x.prof_S1), "provisioned")])
case("N-C8-4", "v0.3.8 C8-4 (R-2): inscripcion no pending -> INVALID_STATE_TRANSITION", lambda c: _world(c, "active"),
     lambda x: [(C8(student=x.S1, klass=x.K1, enrollment=x.E), "INVALID_STATE_TRANSITION")],
     lambda c, x: [("inscripcion", _enr(c, x.K1, x.S1), "active")])
case("N-C8-5", "v0.3.8 C8-5: S suspended -> NOT_FOUND",
     lambda c: (lambda x: (c.execute("UPDATE memberships SET status='suspended' WHERE id=%s", (x.S1,)), x)[1])(_world(c, "pending")),
     lambda x: [(C8(student=x.S1, klass=x.K1, enrollment=x.E), "NOT_FOUND")],
     lambda c, x: [("membresia", _st(c, x.S1), "suspended"), ("inscripcion", _enr(c, x.K1, x.S1), "pending")])

case("I-M1-pending-already", "v0.3.8 §11.1: viva pending -> ALREADY_MEMBER (M1 nunca activa)",
     lambda c: _S1_PENDING(c, _world(c, None)),
     lambda x: [(M1(org=x.org, profile=x.prof_S1, new_id=x.NEW, target_status="active"), "ALREADY_MEMBER")],
     lambda c, x: [("membresia", _st(c, x.S1), "pending")])
case("N-M1-DA6", "v0.3.8 DA-6: suspended + target pending -> INVALID_STATE_TRANSITION",
     lambda c: (lambda x: (c.execute("UPDATE memberships SET status='suspended' WHERE id=%s", (x.S1,)), x)[1])(_world(c, "active")),
     lambda x: [(_op(x, M1(org=x.org, profile=x.prof_S1, new_id=x.NEW, target_status="pending")), "INVALID_STATE_TRANSITION")],
     lambda c, x: [("motivo", x.op.reason, "suspended_to_pending"), ("membresia", _st(c, x.S1), "suspended"),
                   ("inscripcion", _enr(c, x.K1, x.S1), "active")])
case("N-M1-DA7", "v0.3.8 DA-7: klass con viva pending -> INVALID_STATE_TRANSITION",
     lambda c: _S1_PENDING(c, _world(c, None)),
     lambda x: [(_op(x, M1(org=x.org, profile=x.prof_S1, new_id=x.NEW, klass=x.K1)), "INVALID_STATE_TRANSITION")],
     lambda c, x: [("motivo", x.op.reason, "membership_pending"), ("membresia", _st(c, x.S1), "pending"),
                   ("inscripciones", _nenr(c, x.S1), 0)])
case("I-M1-suspended-active", "v0.3.8 §11.1: suspended + target active -> REACTIVATED",
     lambda c: (lambda x: (c.execute("UPDATE memberships SET status='suspended' WHERE id=%s", (x.S1,)), x)[1])(_world(c, None)),
     lambda x: [(M1(org=x.org, profile=x.prof_S1, new_id=x.NEW, target_status="active"), "REACTIVATED")],
     lambda c, x: [("membresia", _st(c, x.S1), "active")])


# --- v0.3.8 etapa 4a: invitaciones con vencimiento y revocacion (DA-2), organizacion activa (DA-3), REVOKE_INV y ORG_UPDATE
# (docs/DISENO_v038.md §5, §6.3, §11.2). Identificadores B7-n de la matriz del diseno.
def _w4(e=None, b7=True, expires="now() + interval '1 day'", inv_status="pending", org="active", klass="active"):
    def f(c):
        x = _world(c, e, b7=b7)
        F.add_invitation(c, x, expires=expires, status=inv_status)
        if org != "active":
            c.execute("UPDATE organizations SET status=%s WHERE id=%s", (org, x.org))
        if klass != "active":
            c.execute("UPDATE classes SET status=%s WHERE id=%s", (klass, x.K1))
        return x
    return f


_EXPIRED = "now() - interval '1 minute'"
_B3 = lambda x: _op(x, B3(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv))
_NO_WRITES_B3 = lambda c, x: [("invitacion", _inv(c, x.inv), "pending"), ("inscripciones", _nenr(c, x.S1), 0)]

case("I-B7-5", "v0.3.8 B7-5 (D5-d): clase archivada no impide activar", _w4(klass="archived"),
     lambda x: [(_B7(x), "OK")],
     lambda c, x: [("perfil", _pf(c, x.prof_S1), "active"), ("inscripcion", _enr(c, x.K1, x.S1), "active"),
                   ("invitacion", _inv(c, x.inv), "accepted")])
case("N-B7-6", "v0.3.8 B7-6: invitacion inexistente -> missing", lambda c: _world(c, None, b7=True),
     lambda x: [(_op(x, B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=F.U())), "INVITATION_INVALID")],
     lambda c, x: [("motivo", x.op.reason, "missing"), ("perfil", _pf(c, x.prof_S1), "provisioned")])
case("N-B7-8", "v0.3.8 B7-8 (DA-2): invitacion vencida -> expired", _w4(expires=_EXPIRED),
     lambda x: [(_B7(x), "INVITATION_INVALID")], lambda c, x: [("motivo", x.op.reason, "expired")] + _NO_WRITES_B7(c, x))
case("N-B7-9", "v0.3.8 B7-9 (DA-2): invitacion revocada -> revoked", _w4(inv_status="revoked"),
     lambda x: [(_B7(x), "INVITATION_INVALID")],
     lambda c, x: [("motivo", x.op.reason, "revoked"), ("perfil", _pf(c, x.prof_S1), "provisioned"),
                   ("invitacion", _inv(c, x.inv), "revoked"), ("inscripciones", _nenr(c, x.S1), 0)])
case("N-B7-10", "v0.3.8 B7-10: reintento tras el exito -> consumed (E, no I)", _w4(),
     lambda x: [(_B7(x), "OK"), (_B7(x), "INVITATION_INVALID")],
     lambda c, x: [("motivo del reintento", x.op.reason, "consumed"), ("perfil", _pf(c, x.prof_S1), "active"),
                   ("invitacion", _inv(c, x.inv), "accepted")])
case("N-B7-11", "v0.3.8 B7-11 (DA-3): organizacion suspendida -> ORG_UNAVAILABLE", _w4(org="suspended"),
     lambda x: [(_B7(x), "ORG_UNAVAILABLE")], _NO_WRITES_B7)
case("N-B7-12", "v0.3.8 B7-12: organizacion suspendida y clase archivada -> ORG_UNAVAILABLE", _w4(org="suspended", klass="archived"),
     lambda x: [(_B7(x), "ORG_UNAVAILABLE")], _NO_WRITES_B7)
case("N-B7-13", "v0.3.8 B7-13: vencida y clase archivada -> expired (el paso 1 va antes)", _w4(expires=_EXPIRED, klass="archived"),
     lambda x: [(_B7(x), "INVITATION_INVALID")], lambda c, x: [("motivo", x.op.reason, "expired")] + _NO_WRITES_B7(c, x))

case("N-B3-expired", "v0.3.8 §11.2 (DA-2): B3 con invitacion vencida", _w4(b7=False, expires=_EXPIRED),
     lambda x: [(_B3(x), "INVITATION_INVALID")], lambda c, x: [("motivo", x.op.reason, "expired")] + _NO_WRITES_B3(c, x))
case("N-B3-revoked", "v0.3.8 §11.2 (DA-2): B3 con invitacion revocada", _w4(b7=False, inv_status="revoked"),
     lambda x: [(_B3(x), "INVITATION_INVALID")],
     lambda c, x: [("motivo", x.op.reason, "revoked"), ("inscripciones", _nenr(c, x.S1), 0)])
case("N-B3-org", "v0.3.8 §11.2: B3 con organizacion suspendida -> ORG_UNAVAILABLE", _w4(b7=False, org="suspended"),
     lambda x: [(_B3(x), "ORG_UNAVAILABLE")], _NO_WRITES_B3)
case("N-B3-class", "v0.3.8 §11.2: B3 con clase archivada -> INVITATION_INVALID sin consumir", _w4(b7=False, klass="archived"),
     lambda x: [(_B3(x), "INVITATION_INVALID")], lambda c, x: [("motivo", x.op.reason, "class_not_active")] + _NO_WRITES_B3(c, x))

case("I-REVOKE-INV", "v0.3.8 DA-2: REVOKE_INV pending -> revoked; repetir -> INVALID_STATE_TRANSITION; B7 despues -> revoked",
     _w4(),
     lambda x: [(RevokeInvitation(invitation=x.inv), "OK"), (RevokeInvitation(invitation=x.inv), "INVALID_STATE_TRANSITION"),
                (_B7(x), "INVITATION_INVALID")],
     lambda c, x: [("invitacion", _inv(c, x.inv), "revoked"), ("motivo de B7", x.op.reason, "revoked"),
                   ("perfil", _pf(c, x.prof_S1), "provisioned")])
case("N-REVOKE-INV", "v0.3.8 DA-2: REVOKE_INV de una invitacion aceptada o inexistente", _w4(b7=False, inv_status="accepted"),
     lambda x: [(RevokeInvitation(invitation=x.inv), "INVALID_STATE_TRANSITION"), (RevokeInvitation(invitation=F.U()), "NOT_FOUND")],
     lambda c, x: [("invitacion", _inv(c, x.inv), "accepted")])
case("I-ORG-UPDATE", "v0.3.8 §11.2: ORG_UPDATE suspender, repetir, reactivar; inexistente -> NOT_FOUND",
     lambda c: _world(c, None),
     lambda x: [(OrgUpdate(org=x.org, status="suspended"), "OK"), (OrgUpdate(org=x.org, status="suspended"), "INVALID_STATE_TRANSITION"),
                (OrgUpdate(org=x.org, status="active"), "OK"), (OrgUpdate(org=F.U(), status="suspended"), "NOT_FOUND")],
     lambda c, x: [("organizacion", _one(c, "SELECT status FROM organizations WHERE id=%s", x.org), "active")])


# --- v0.3.8 etapa 4b: C6 por modo (DISENO_v038 §7), max_uses (§8), REVOKE_CODE (DA-5), reintentos (§7.3.6) y fronteras de tiempo.
# Las filas de capacidad (A15, A16, U15, U16 y la parte de capacidad de N4) son de la etapa 4c.
class SetClock:
    """Paso de prueba (no es una operacion): fija pocg.fixed_clock en la sesion de las operaciones. run_case lo suelta siempre."""
    name = "CLOCK"
    def __init__(self, expr, params=()):
        self.expr, self.params, self.label_steps = expr, params, False
    def run_all(self, c):
        c.execute(f"SELECT set_config('pocg.fixed_clock', ({self.expr})::text, false)", self.params)
        return dict(result="CLOCK", sqlstate=None, error=None, enrollment_result=None)


def _c6w(mode, m, e, max_uses=None, use_count=0, code="active", expires="now()+interval '1 day'", klass="active",
         org="active", prof="active"):
    """Mundo de C6: el actor es x.actor. m: none | pending | active | suspended | removed (S1); e: none | pending | active |
    removed (inscripcion de S1 en K1). prof='provisioned' crea un actor nuevo sin membresia (G6)."""
    def f(c):
        x = _world(c, None)
        F.set_mode(c, x.org, mode)
        if prof != "active" or m == "none":
            x.actor = F.U(); c.execute("INSERT INTO profiles VALUES (%s,%s)", (x.actor, prof))
            x.mem = None
        else:
            x.actor, x.mem = x.prof_S1, x.S1
            if m != "active":
                c.execute("UPDATE memberships SET status=%s WHERE id=%s", (m, x.S1))
            if e != "none":
                x.E = F.add_enrollment(c, x, x.S1, x.K1, e)
                if e == "removed":
                    c.execute("UPDATE class_enrollments SET removed_at=now() - interval '1 day', removal_reason='manual' WHERE id=%s", (x.E,))
        F.add_code(c, x, max_uses=max_uses, use_count=use_count, status=code, expires=expires)
        x.uc0 = use_count
        if klass != "active":
            c.execute("UPDATE classes SET status=%s WHERE id=%s", (klass, x.K1))
        if org != "active":
            c.execute("UPDATE organizations SET status=%s WHERE id=%s", (org, x.org))
        x.NEWM = F.U()
        return x
    return f


def _c6op(x, **k):
    return _op(x, C6(profile=x.actor, code=x.code, new_id=x.NEWM, **k))


def _mfinal(c, x):
    return _one(c, "SELECT status FROM memberships WHERE organization_id=%s AND user_id=%s AND role='student' AND anonymized_at IS NULL",
                x.org, x.actor)


def _efinal(c, x):
    return _one(c, "SELECT e.status FROM class_enrollments e JOIN memberships m ON m.id = e.student_membership_id "
                   "WHERE e.class_id=%s AND m.organization_id=%s AND m.user_id=%s AND m.anonymized_at IS NULL",
                x.K1, x.org, x.actor)


def _duso(c, x):
    return _one(c, "SELECT use_count FROM class_join_codes WHERE id=%s", x.code) - x.uc0


def _c6checks(cat, mf, ef, duso, change):
    """Comprobaciones de una fila de §7.3: estado final, Δuso y, en T/I, los campos de respuesta frente a lo persistido."""
    def f(c, x):
        m_db, e_db = _mfinal(c, x), _efinal(c, x)
        out = [("m final", m_db, mf), ("e final", e_db, ef), ("Δuso", _duso(c, x), duso)]
        if cat in ("T", "I"):
            out += [("respuesta membership_status = persistido", x.op.membership_status, m_db),
                    ("respuesta enrollment_status = persistido", x.op.enrollment_status, e_db)]
        else:
            out += [("sin campos de estado (E)", (x.op.membership_status, x.op.enrollment_status), (None, None))]
        out.append(("membership_change", x.op.membership_change, change if cat == "T" else None))
        return out
    return f


_EXP = "now() - interval '1 minute'"
# (id, modo, m, e, condiciones, resultado, cat, m final, e final, Δuso, membership_change)
C6_ROWS = [
    ("G1", "code_auto", "active", "active", dict(code="missing"), "CODE_INVALID", "E", "active", "active", 0, None),
    ("G2", "code_auto", "active", "active", dict(code="revoked"), "CODE_INVALID", "E", "active", "active", 0, None),
    ("G3", "code_auto", "active", "active", dict(expires=_EXP), "CODE_INVALID", "E", "active", "active", 0, None),
    ("G4", "code_auto", "active", "none", dict(klass="archived"), "CODE_INVALID", "E", "active", None, 0, None),
    ("G5", "code_auto", "active", "none", dict(org="suspended"), "CODE_INVALID", "E", "active", None, 0, None),
    ("G6", "code_auto", "none", "none", dict(prof="provisioned"), "CODE_INVALID", "E", None, None, 0, None),
    ("I1", "invite_only", "active", "none", {}, "OK", "T", "active", "pending", 1, "unchanged"),
    ("I2", "invite_only", "active", "removed", {}, "REACTIVATED_PENDING", "T", "active", "pending", 1, "unchanged"),
    ("I3", "invite_only", "active", "pending", {}, "ALREADY_PENDING", "I", "active", "pending", 0, None),
    ("I3-agotado", "invite_only", "active", "pending", dict(max_uses=1, use_count=1), "ALREADY_PENDING", "I", "active", "pending", 0, None),
    ("I4", "invite_only", "active", "active", {}, "ALREADY_ENROLLED", "I", "active", "active", 0, None),
    ("I4-agotado", "invite_only", "active", "active", dict(max_uses=1, use_count=1), "ALREADY_ENROLLED", "I", "active", "active", 0, None),
    ("I5-ninguna", "invite_only", "active", "none", dict(max_uses=1, use_count=1), "CODE_INVALID", "E", "active", None, 0, None),
    ("I5-removed", "invite_only", "active", "removed", dict(max_uses=1, use_count=1), "CODE_INVALID", "E", "active", "removed", 0, None),
    ("I6-ninguna", "invite_only", "none", "none", {}, "CODE_INVALID", "E", None, None, 0, None),
    ("I6-pending", "invite_only", "pending", "none", {}, "CODE_INVALID", "E", "pending", None, 0, None),
    ("I6-suspended", "invite_only", "suspended", "none", {}, "CODE_INVALID", "E", "suspended", None, 0, None),
    ("I6-removed", "invite_only", "removed", "none", {}, "CODE_INVALID", "E", "removed", None, 0, None),
    ("A1", "code_with_approval", "none", "none", {}, "OK", "T", "pending", "pending", 1, "created"),
    ("A2", "code_with_approval", "removed", "none", {}, "OK", "T", "pending", "pending", 1, "reactivated"),
    ("A3", "code_with_approval", "removed", "removed", {}, "REACTIVATED_PENDING", "T", "pending", "pending", 1, "reactivated"),
    ("A4", "code_with_approval", "pending", "none", {}, "OK", "T", "pending", "pending", 1, "unchanged"),
    ("A5", "code_with_approval", "pending", "removed", {}, "REACTIVATED_PENDING", "T", "pending", "pending", 1, "unchanged"),
    ("A6", "code_with_approval", "pending", "pending", {}, "ALREADY_PENDING", "I", "pending", "pending", 0, None),
    ("A6-agotado", "code_with_approval", "pending", "pending", dict(max_uses=1, use_count=1), "ALREADY_PENDING", "I", "pending", "pending", 0, None),
    ("A7", "code_with_approval", "active", "none", {}, "OK", "T", "active", "pending", 1, "unchanged"),
    ("A8", "code_with_approval", "active", "removed", {}, "REACTIVATED_PENDING", "T", "active", "pending", 1, "unchanged"),
    ("A9", "code_with_approval", "active", "pending", {}, "ALREADY_PENDING", "I", "active", "pending", 0, None),
    ("A9-agotado", "code_with_approval", "active", "pending", dict(max_uses=1, use_count=1), "ALREADY_PENDING", "I", "active", "pending", 0, None),
    ("A10", "code_with_approval", "active", "active", {}, "ALREADY_ENROLLED", "I", "active", "active", 0, None),
    ("A10-agotado", "code_with_approval", "active", "active", dict(max_uses=1, use_count=1), "ALREADY_ENROLLED", "I", "active", "active", 0, None),
    ("A11", "code_with_approval", "suspended", "active", {}, "CODE_INVALID", "E", "suspended", "active", 0, None),
    ("A12", "code_with_approval", "pending", "active", {}, "INTERNAL", "E", "pending", "active", 0, None),
    ("A13-pending", "code_with_approval", "removed", "pending", {}, "INTERNAL", "E", "removed", "pending", 0, None),
    ("A13-active", "code_with_approval", "removed", "active", {}, "INTERNAL", "E", "removed", "active", 0, None),
    ("U1", "code_auto", "none", "none", {}, "OK", "T", "active", "active", 1, "created"),
    ("U2", "code_auto", "removed", "none", {}, "OK", "T", "pending", "pending", 1, "reactivated"),
    ("U3", "code_auto", "removed", "removed", {}, "REACTIVATED_PENDING", "T", "pending", "pending", 1, "reactivated"),
    ("U4", "code_auto", "pending", "none", {}, "OK", "T", "pending", "pending", 1, "unchanged"),
    ("U5", "code_auto", "pending", "removed", {}, "REACTIVATED_PENDING", "T", "pending", "pending", 1, "unchanged"),
    ("U6", "code_auto", "pending", "pending", {}, "ALREADY_PENDING", "I", "pending", "pending", 0, None),
    ("U6-agotado", "code_auto", "pending", "pending", dict(max_uses=1, use_count=1), "ALREADY_PENDING", "I", "pending", "pending", 0, None),
    ("U7", "code_auto", "active", "none", {}, "OK", "T", "active", "active", 1, "unchanged"),
    ("U8", "code_auto", "active", "removed", {}, "REACTIVATED_PENDING", "T", "active", "pending", 1, "unchanged"),
    ("U9", "code_auto", "active", "pending", {}, "ALREADY_PENDING", "I", "active", "pending", 0, None),
    ("U9-agotado", "code_auto", "active", "pending", dict(max_uses=1, use_count=1), "ALREADY_PENDING", "I", "active", "pending", 0, None),
    ("U10", "code_auto", "active", "active", {}, "ALREADY_ENROLLED", "I", "active", "active", 0, None),
    ("U10-agotado", "code_auto", "active", "active", dict(max_uses=1, use_count=1), "ALREADY_ENROLLED", "I", "active", "active", 0, None),
    ("U11", "code_auto", "suspended", "active", {}, "CODE_INVALID", "E", "suspended", "active", 0, None),
    ("U12", "code_auto", "pending", "active", {}, "INTERNAL", "E", "pending", "active", 0, None),
    ("U13-pending", "code_auto", "removed", "pending", {}, "INTERNAL", "E", "removed", "pending", 0, None),
    ("U13-active", "code_auto", "removed", "active", {}, "INTERNAL", "E", "removed", "active", 0, None),
]
# A14 / U14: las filas T sin cambio de capacidad... y con alta, con el codigo AGOTADO -> CODE_INVALID sin cambios
for _base, _mode, _m, _e in (("A1", "code_with_approval", "none", "none"), ("A2", "code_with_approval", "removed", "none"),
                             ("A3", "code_with_approval", "removed", "removed"), ("A4", "code_with_approval", "pending", "none"),
                             ("A5", "code_with_approval", "pending", "removed"), ("A7", "code_with_approval", "active", "none"),
                             ("A8", "code_with_approval", "active", "removed"), ("U1", "code_auto", "none", "none"),
                             ("U2", "code_auto", "removed", "none"), ("U3", "code_auto", "removed", "removed"),
                             ("U4", "code_auto", "pending", "none"), ("U5", "code_auto", "pending", "removed"),
                             ("U7", "code_auto", "active", "none"), ("U8", "code_auto", "active", "removed")):
    C6_ROWS.append((("A14-" if _base[0] == "A" else "U14-") + _base, _mode, _m, _e, dict(max_uses=2, use_count=2), "CODE_INVALID", "E",
                    None if _m == "none" else _m, None if _e == "none" else _e, 0, None))
# N1 (max_uses NULL con use_count 10^6) y N2 (max_uses = N, use_count = N - 1)
for _base, _mode, _m in (("I1", "invite_only", "active"), ("A1", "code_with_approval", "none"), ("U1", "code_auto", "none"),
                         ("U7", "code_auto", "active")):
    _r = next(r for r in C6_ROWS if r[0] == _base)
    C6_ROWS.append(("N1-" + _base, _mode, _m, "none", dict(use_count=10 ** 6), _r[5], _r[6], _r[7], _r[8], 1, _r[10]))
    if _base != "U7":
        C6_ROWS.append(("N2-" + _base, _mode, _m, "none", dict(max_uses=3, use_count=2), _r[5], _r[6], _r[7], _r[8], 1, _r[10]))

for (_id, _mode, _m, _e, _cond, _res, _cat, _mf, _ef, _du, _ch) in C6_ROWS:
    _cond = dict(_cond); _missing = _cond.pop("code", None) == "missing"
    if _id == "G2":
        _cond["code"] = "revoked"
    _inj = None
    if _res == "INTERNAL":                       # 4c: la V14 previa solo por inyeccion (T-V14 permanente)
        _inj = (lambda _m: (lambda x: [("UPDATE memberships SET status=%s WHERE id=%s", (_m, x.S1), "memberships", 1)]))(_m)
    case(f"C6-{_id}", f"v0.3.8 §7.3 fila {_id} ({_mode}, m={_m}, e={_e})",
         _c6w(_mode, "active" if _res == "INTERNAL" else _m, _e, **_cond),
         (lambda x, _missing=_missing, _res=_res: [((_op(x, C6(profile=x.actor, code=F.U(), new_id=x.NEWM)) if _missing
                                                   else _c6op(x)), _res)]),
         (lambda c, x, _cat=_cat, _mf=_mf, _ef=_ef, _du=_du, _ch=_ch, _missing=_missing, _res=_res:
             ([("m final", _mfinal(c, x), _mf), ("e final", _efinal(c, x), _ef)] if _missing
              else _c6checks(_cat, _mf, _ef, _du, _ch)(c, x))
             + ([("motivo", x.op.reason, "integrity_v14")] if _res == "INTERNAL" else [])),
         expect_v={"V14": 1} if _res == "INTERNAL" else None, inject=_inj)

# R-1 (ENMIENDA E1): un profesor que canjea un codigo se trata como usuario SIN membresia de estudiante
def _c6_teacher(mode):
    def f(c):
        x = _world(c, None); F.set_mode(c, x.org, mode); F.add_code(c, x)
        x.actor, x.mem, x.uc0, x.NEWM = x.prof_P1, None, 0, F.U()
        return x
    return f
for _mode, _res, _mf, _ef, _du in (("invite_only", "CODE_INVALID", None, None, 0), ("code_with_approval", "OK", "pending", "pending", 1),
                                   ("code_auto", "OK", "active", "active", 1)):
    case(f"C6-R1-teacher-{_mode}", f"R-1: profesor canjea en {_mode} -> como sin membresia de estudiante", _c6_teacher(_mode),
         lambda x, _res=_res: [(_c6op(x), _res)],
         lambda c, x, _mf=_mf, _ef=_ef, _du=_du: [
             ("profesor intacto", _one(c, "SELECT status||'/'||role FROM memberships WHERE id=%s", x.P1), "active/teacher"),
             ("estudiante", _one(c, "SELECT status FROM memberships WHERE organization_id=%s AND user_id=%s AND role='student'",
                                 x.org, x.prof_P1), _mf),
             ("inscripcion", _one(c, "SELECT e.status FROM class_enrollments e JOIN memberships m ON m.id=e.student_membership_id "
                                    "WHERE e.class_id=%s AND m.user_id=%s", x.K1, x.prof_P1), _ef),
             ("Δuso", _duso(c, x), _du)])

# Reintentos (§7.3.6): primer canje T confirmado y segundo canje identico -> I, sin escrituras, Δuso total = 1
RETRIES = [("I1", "invite_only", "active", "none", "OK", "ALREADY_PENDING", "active", "pending"),
           ("I2", "invite_only", "active", "removed", "REACTIVATED_PENDING", "ALREADY_PENDING", "active", "pending"),
           ("A1", "code_with_approval", "none", "none", "OK", "ALREADY_PENDING", "pending", "pending"),
           ("A2", "code_with_approval", "removed", "none", "OK", "ALREADY_PENDING", "pending", "pending"),
           ("A3", "code_with_approval", "removed", "removed", "REACTIVATED_PENDING", "ALREADY_PENDING", "pending", "pending"),
           ("A4", "code_with_approval", "pending", "none", "OK", "ALREADY_PENDING", "pending", "pending"),
           ("A5", "code_with_approval", "pending", "removed", "REACTIVATED_PENDING", "ALREADY_PENDING", "pending", "pending"),
           ("A7", "code_with_approval", "active", "none", "OK", "ALREADY_PENDING", "active", "pending"),
           ("A8", "code_with_approval", "active", "removed", "REACTIVATED_PENDING", "ALREADY_PENDING", "active", "pending"),
           ("U1", "code_auto", "none", "none", "OK", "ALREADY_ENROLLED", "active", "active"),
           ("U2", "code_auto", "removed", "none", "OK", "ALREADY_PENDING", "pending", "pending"),
           ("U3", "code_auto", "removed", "removed", "REACTIVATED_PENDING", "ALREADY_PENDING", "pending", "pending"),
           ("U4", "code_auto", "pending", "none", "OK", "ALREADY_PENDING", "pending", "pending"),
           ("U5", "code_auto", "pending", "removed", "REACTIVATED_PENDING", "ALREADY_PENDING", "pending", "pending"),
           ("U7", "code_auto", "active", "none", "OK", "ALREADY_ENROLLED", "active", "active"),
           ("U8", "code_auto", "active", "removed", "REACTIVATED_PENDING", "ALREADY_PENDING", "active", "pending")]
for (_b, _mode, _m, _e, _r1, _r2, _mf, _ef) in RETRIES:
    for _suffix, _cond in (("", {}), ("-lastuse", dict(max_uses=1))):     # -lastuse: el primer canje gasta el ultimo uso
        case(f"I-C6-retry-{_b}{_suffix}", f"v0.3.8 §7.3.6: {_b} y reintento identico (I, sin escrituras, sin uso)",
             _c6w(_mode, _m, _e, **_cond),
             (lambda x, _r1=_r1, _r2=_r2: [(_c6op(x), _r1), (C6(profile=x.actor, code=x.code, new_id=F.U()), _r2),
                                          (_op(x, C6(profile=x.actor, code=x.code, new_id=F.U())), _r2)]),
             (lambda c, x, _mf=_mf, _ef=_ef: [("m final", _mfinal(c, x), _mf), ("e final", _efinal(c, x), _ef),
                                             ("Δuso total", _duso(c, x), 1),
                                             ("respuesta del reintento = persistido",
                                              (x.op.membership_status, x.op.enrollment_status), (_mf, _ef)),
                                             ("reintento sin membership_change", x.op.membership_change, None)]))

_REVOKE = lambda x: RevokeCode(code=x.code)
_CLOCK_PAST_CODE = lambda x: SetClock("SELECT expires_at + interval '1 second' FROM class_join_codes WHERE id = %s", (x.code,))
for _cid, _mode, _m, _r1, _mid, _want_e in (
        ("I-C6-retry-revoked", "code_auto", "none", "OK", _REVOKE, "active"),
        ("I-C6-retry-revoked-pending", "code_with_approval", "none", "OK", _REVOKE, "pending"),
        ("I-C6-retry-expired", "code_auto", "none", "OK", _CLOCK_PAST_CODE, "active"),
        ("I-C6-retry-expired-pending", "code_with_approval", "none", "OK", _CLOCK_PAST_CODE, "pending")):
    case(_cid, "v0.3.8 §7.3.6: la idempotencia no salta la revocacion ni el vencimiento", _c6w(_mode, _m, "none"),
         (lambda x, _r1=_r1, _mid=_mid: [(_c6op(x), _r1), (_mid(x), "OK" if _mid is _REVOKE else "CLOCK"),
                                        (_op(x, C6(profile=x.actor, code=x.code, new_id=F.U())), "CODE_INVALID")]),
         (lambda c, x, _want_e=_want_e: [("e final", _efinal(c, x), _want_e), ("Δuso total", _duso(c, x), 1),
                                        ("sin campos de estado (E)", (x.op.membership_status, x.op.enrollment_status), (None, None))]))
case("I-C6-retry-lastuse-expired", "v0.3.8 §7.3.6: agotado y vencido -> CODE_INVALID (el paso 1 va antes que la idempotencia)",
     _c6w("code_with_approval", "none", "none", max_uses=1),
     lambda x: [(_c6op(x), "OK"), (_CLOCK_PAST_CODE(x), "CLOCK"), (_op(x, C6(profile=x.actor, code=x.code, new_id=F.U())), "CODE_INVALID")],
     lambda c, x: [("motivo", x.op.reason, "expired"), ("Δuso total", _duso(c, x), 1)])

# Fronteras de tiempo (pendientes de la etapa 4a para invitaciones; tambien para codigos): vencida si expires_at <= t
case("T-INV-boundary", "v0.3.8 DA-2: invitacion con expires_at = t -> vencida (B7)", _w4(),
     lambda x: [(SetClock("SELECT expires_at FROM invitations WHERE id = %s", (x.inv,)), "CLOCK"), (_B7(x), "INVITATION_INVALID")],
     lambda c, x: [("motivo", x.op.reason, "expired")] + _NO_WRITES_B7(c, x))
case("T-INV-boundary-1us", "v0.3.8 DA-2: invitacion con expires_at = t + 1 microsegundo -> vigente (B7)", _w4(),
     lambda x: [(SetClock("SELECT expires_at - interval '1 microsecond' FROM invitations WHERE id = %s", (x.inv,)), "CLOCK"),
                (_B7(x), "OK")],
     lambda c, x: [("perfil", _pf(c, x.prof_S1), "active")])
case("T-CODE-boundary", "v0.3.8: codigo con expires_at = t -> vencido (C6)", _c6w("code_auto", "none", "none"),
     lambda x: [(SetClock("SELECT expires_at FROM class_join_codes WHERE id = %s", (x.code,)), "CLOCK"), (_c6op(x), "CODE_INVALID")],
     lambda c, x: [("motivo", x.op.reason, "expired"), ("Δuso", _duso(c, x), 0)])

# REVOKE_CODE (DA-5) y ORG_UPDATE con modo
case("I-REVOKE-CODE", "v0.3.8 DA-5: REVOKE_CODE active -> revoked; repetir -> INVALID_STATE_TRANSITION; inexistente -> NOT_FOUND",
     _c6w("code_auto", "active", "none"),
     lambda x: [(RevokeCode(code=x.code), "OK"), (RevokeCode(code=x.code), "INVALID_STATE_TRANSITION"),
                (RevokeCode(code=F.U()), "NOT_FOUND"), (_c6op(x), "CODE_INVALID")],
     lambda c, x: [("codigo", _one(c, "SELECT status FROM class_join_codes WHERE id=%s", x.code), "revoked"),
                   ("motivo de C6", x.op.reason, "revoked")])
case("I-ORG-UPDATE-mode", "v0.3.8 §11.2: ORG_UPDATE cambia el modo; el mismo modo -> INVALID_STATE_TRANSITION",
     lambda c: _world(c, None),
     lambda x: [(OrgUpdate(org=x.org, mode="code_auto"), "OK"), (OrgUpdate(org=x.org, mode="code_auto"), "INVALID_STATE_TRANSITION")],
     lambda c, x: [("modo", _one(c, "SELECT mode FROM organizations WHERE id=%s", x.org), "code_auto")])


# --- v0.3.8 etapa 4c: capacidad POR CLASE (docs/ENMIENDA_v038_4c.md E2-E4, E6). Recuento = inscripciones pending + active de la
# clase; limite = seat_base + paquetes active no vencidos (expires_at > t). Solo las transiciones que SUBEN el recuento consultan.
def _one_enr(x):
    return x._enr3


def _counted(c, K):
    return _one(c, "SELECT count(*) FROM class_enrollments WHERE class_id=%s AND status IN ('pending','active')", K)


def _setcap(c, K, mode):
    """full: seat_base = recuento (sin plaza); last: recuento + 1 (ultima plaza); null: sin configurar."""
    n = _counted(c, K)
    c.execute("UPDATE classes SET seat_base=%s WHERE id=%s", ({"full": n, "last": n + 1, "null": None}[mode], K))


def _capw(inner, mode):
    def f(c):
        x = inner(c); _setcap(c, x.K1, mode); x.n0 = _counted(c, x.K1); return x
    return f


_T_ROWS = [r for r in C6_ROWS if r[6] == "T" and "-" not in r[0]]          # I1, I2, A1-A5, A7, A8, U1-U5, U7, U8
_I_ROWS = [r for r in C6_ROWS if r[6] == "I" and "-" not in r[0]]          # I3, I4, A6, A9, A10, U6, U9, U10
for (_id, _mode, _m, _e, _cond, _res, _cat, _mf, _ef, _du, _ch) in _T_ROWS:
    _m0, _e0 = (None if _m == "none" else _m), (None if _e == "none" else _e)
    for _cap, _want, _why in (("full", "ENTITLEMENT_LIMIT", "class_seats"), ("null", "INTERNAL", "entitlement_not_configured")):
        case(f"CAP-{_cap}-C6-{_id}", f"4c E2: fila T {_id} con la clase {'llena' if _cap == 'full' else 'sin limite'} -> {_want}",
             _capw(_c6w(_mode, _m, _e, **_cond), _cap), (lambda x, _want=_want: [(_c6op(x), _want)]),
             (lambda c, x, _m0=_m0, _e0=_e0, _why=_why: [
                 ("motivo", x.op.reason, _why), ("m sin cambios", _mfinal(c, x), _m0), ("e sin cambios", _efinal(c, x), _e0),
                 ("Δuso", _duso(c, x), 0), ("recuento sin cambios", _counted(c, x.K1), x.n0),
                 ("sin campos de estado (E)", (x.op.membership_status, x.op.enrollment_status), (None, None))]))
    case(f"CAP-last-C6-{_id}", f"4c E2: fila T {_id} con la ULTIMA plaza -> {_res}; recuento = limite",
         _capw(_c6w(_mode, _m, _e, **_cond), "last"), (lambda x, _res=_res: [(_c6op(x), _res)]),
         (lambda c, x, _cat=_cat, _mf=_mf, _ef=_ef, _du=_du, _ch=_ch:
             _c6checks(_cat, _mf, _ef, _du, _ch)(c, x) +
             [("recuento = limite", _counted(c, x.K1), _one(c, "SELECT seat_base FROM classes WHERE id=%s", x.K1))]))
for (_id, _mode, _m, _e, _cond, _res, _cat, _mf, _ef, _du, _ch) in _I_ROWS:
    for _cap in ("full", "null"):
        case(f"N4-{_cap}-C6-{_id}", f"4c E2 (N4): fila idempotente {_id} con la clase {_cap}: el limite NO se consulta -> {_res}",
             _capw(_c6w(_mode, _m, _e, **_cond), _cap), (lambda x, _res=_res: [(_c6op(x), _res)]),
             _c6checks(_cat, _mf, _ef, _du, _ch))

case("CAP-full-pending-counts", "4c E2 (respuesta 1): un PENDIENTE ocupa plaza: la unica inscripcion de K1 es pending y el "
     "limite es 1 -> ENTITLEMENT_LIMIT",
     _capw(lambda c: (lambda x: (F.add_enrollment(c, x, x.S2, x.K1, "pending"), x)[1])(_c6w("code_auto", "none", "none")(c)), "full"),
     lambda x: [(_c6op(x), "ENTITLEMENT_LIMIT")], lambda c, x: [("recuento", _counted(c, x.K1), 1)])

# Paquetes de plazas (E3): ADD_SEATS abre plaza; vencido (frontera expires_at = t) o cancelado no cuenta
def _fullpack(expires="NULL", status="active", seats=1):
    def f(c):
        x = _c6w("code_auto", "none", "none")(c); _setcap(c, x.K1, "full")
        x.pack = F.U()
        c.execute(f"INSERT INTO class_seat_packs (id, class_id, seats, status, expires_at) VALUES (%s,%s,%s,%s,{expires})",
                  (x.pack, x.K1, seats, status))
        x.n0 = _counted(c, x.K1)
        return x
    return f
case("CAP-pack-active", "4c E3: clase llena + paquete active de 1 plaza -> C6 OK", _fullpack(),
     lambda x: [(_c6op(x), "OK")], lambda c, x: [("recuento", _counted(c, x.K1), x.n0 + 1)])
case("CAP-pack-cancelled", "4c E3: paquete cancelado no cuenta -> ENTITLEMENT_LIMIT", _fullpack(status="cancelled"),
     lambda x: [(_c6op(x), "ENTITLEMENT_LIMIT")], lambda c, x: [("recuento", _counted(c, x.K1), x.n0)])
case("CAP-pack-boundary", "4c E3: paquete con expires_at = t -> ya no cuenta (vencido)", _fullpack(expires="now() + interval '1 hour'"),
     lambda x: [(SetClock("SELECT expires_at FROM class_seat_packs WHERE id=%s", (x.pack,)), "CLOCK"), (_c6op(x), "ENTITLEMENT_LIMIT")],
     lambda c, x: [("motivo", x.op.reason, "class_seats"), ("recuento", _counted(c, x.K1), x.n0)])
case("CAP-pack-boundary-1us", "4c E3: paquete con expires_at = t + 1 µs -> cuenta", _fullpack(expires="now() + interval '1 hour'"),
     lambda x: [(SetClock("SELECT expires_at - interval '1 microsecond' FROM class_seat_packs WHERE id=%s", (x.pack,)), "CLOCK"),
                (_c6op(x), "OK")],
     lambda c, x: [("recuento", _counted(c, x.K1), x.n0 + 1)])
case("CAP-add-seats", "4c E3: clase llena -> ENTITLEMENT_LIMIT; ADD_SEATS(+5) -> OK; el canje repetido entra",
     _capw(_c6w("code_auto", "none", "none"), "full"),
     lambda x: [(C6(profile=x.actor, code=x.code, new_id=x.NEWM), "ENTITLEMENT_LIMIT"), (AddSeats(klass=x.K1, seats=5), "OK"),
                (_c6op(x), "OK")],
     lambda c, x: [("recuento", _counted(c, x.K1), x.n0 + 1),
                   ("paquetes", _one(c, "SELECT count(*) FROM class_seat_packs WHERE class_id=%s AND status='active'", x.K1), 1)])
case("CAP-over-limit", "4c E2 (respuesta 2): cancelar el paquete deja la clase POR ENCIMA del limite: nadie sale; las altas se "
     "rechazan; V11 sigue limpia", _fullpack(),
     lambda x: [(C6(profile=x.actor, code=x.code, new_id=x.NEWM), "OK"), (CancelSeats(pack=x.pack), "OK"),
                (C7(student=x.S2, klass=x.K1), "ENTITLEMENT_LIMIT")],
     lambda c, x: [("recuento > limite efectivo", _counted(c, x.K1) > _one(c, "SELECT seat_base FROM classes WHERE id=%s", x.K1), True),
                   ("la alta de antes sigue", _efinal(c, x), "active")])
case("I-ADD-SEATS-states", "4c E3: ADD_SEATS en clase archivada -> CLASS_INVALID; inexistente -> NOT_FOUND",
     lambda c: _world(c, None),
     lambda x: [(AddSeats(klass=x.K2, seats=5), "CLASS_INVALID"), (AddSeats(klass=F.U(), seats=5), "NOT_FOUND")],
     lambda c, x: [("sin paquetes", _one(c, "SELECT count(*) FROM class_seat_packs WHERE class_id=%s", x.K2), 0)])
case("I-CANCEL-SEATS-states", "4c E3: CANCEL_SEATS active -> cancelled; repetir -> INVALID_STATE_TRANSITION; inexistente -> NOT_FOUND",
     _fullpack(), lambda x: [(CancelSeats(pack=x.pack), "OK"), (CancelSeats(pack=x.pack), "INVALID_STATE_TRANSITION"),
                             (CancelSeats(pack=F.U()), "NOT_FOUND")],
     lambda c, x: [("paquete", _one(c, "SELECT status FROM class_seat_packs WHERE id=%s", x.pack), "cancelled")])

# Las demas altas tambien consultan el limite (C7, B3, B7, M1 con clase); las transiciones sin Δ no
case("CAP-full-C7-new", "4c E2: C7 (∅ -> active) con la clase llena -> ENTITLEMENT_LIMIT",
     _capw(lambda c: _world(c, None), "full"), lambda x: [(C7(student=x.S1, klass=x.K1), "ENTITLEMENT_LIMIT")],
     lambda c, x: [("inscripciones", _nenr(c, x.S1), 0)])
case("CAP-full-C7-react", "4c E2: C7 (removed -> active) con la clase llena -> ENTITLEMENT_LIMIT",
     _capw(lambda c: _world(c, "removed"), "full"), lambda x: [(C7(student=x.S1, klass=x.K1), "ENTITLEMENT_LIMIT")],
     lambda c, x: [("inscripcion", _one(c, "SELECT status FROM class_enrollments WHERE id=%s", x.E), "removed")])
case("N4-full-C7-idem", "4c E2: C7 sobre una inscripcion active con la clase llena -> ALREADY_ENROLLED (no consulta)",
     _capw(lambda c: _world(c, "active"), "full"), lambda x: [(C7(student=x.S1, klass=x.K1), "ALREADY_ENROLLED")],
     lambda c, x: [("inscripcion", _one(c, "SELECT status FROM class_enrollments WHERE id=%s", x.E), "active")])
case("CAP-full-B3", "4c E2: B3 con la clase llena -> ENTITLEMENT_LIMIT SIN consumir la invitacion",
     _capw(_w4(b7=False), "full"), lambda x: [(_B3(x), "ENTITLEMENT_LIMIT")], lambda c, x: _NO_WRITES_B3(c, x))
case("N4-full-B3-promoted", "4c E2: B3 pending -> active con la clase llena -> PROMOTED (Δ 0, no consulta)",
     _capw(_w4(e="pending", b7=False), "full"), lambda x: [(_B3(x), "PROMOTED")],
     lambda c, x: [("inscripcion", _one(c, "SELECT status FROM class_enrollments WHERE id=%s", x.E), "active"),
                   ("invitacion", _inv(c, x.inv), "accepted")])
case("CAP-full-B7", "4c E2: B7 con la clase llena -> ENTITLEMENT_LIMIT y NO activa nada (todo o nada)",
     _capw(_w4(), "full"), lambda x: [(_B7(x), "ENTITLEMENT_LIMIT")],
     lambda c, x: _NO_WRITES_B7(c, x) + [("membresia", _st(c, x.S1), "pending")])
case("N4-full-B7-promoted", "4c E2: B7 con inscripcion pending y la clase llena -> PROMOTED (Δ 0)",
     _capw(_w4(e="pending"), "full"), lambda x: [(_B7(x), "PROMOTED")],
     lambda c, x: [("perfil", _pf(c, x.prof_S1), "active"), ("membresia", _st(c, x.S1), "active")])
case("CAP-full-M1-class", "4c E2: M1 con clase llena -> ENTITLEMENT_LIMIT ANTES de crear la membresia",
     _capw(lambda c: (lambda x: (setattr(x, "pf", F.U()), c.execute("INSERT INTO profiles VALUES (%s,'active')", (x.pf,)), x)[2])(
         _world(c, None)), "full"),
     lambda x: [(M1(org=x.org, profile=x.pf, new_id=x.NEW, klass=x.K1), "ENTITLEMENT_LIMIT")],
     lambda c, x: [("sin membresia nueva", _one(c, "SELECT count(*) FROM memberships WHERE user_id=%s", x.pf), 0)])
case("N4-full-C8", "4c E2: C8 (pending -> active) con la clase llena -> OK (Δ 0)",
     _capw(lambda c: _world(c, "pending"), "full"),
     lambda x: [(C8(student=x.S1, klass=x.K1, enrollment=x.E), "OK")],
     lambda c, x: [("inscripcion", _one(c, "SELECT status FROM class_enrollments WHERE id=%s", x.E), "active")])

# CANCEL_PENDING (E4, respuesta 1): libera la plaza; la membresia pending sin otra solicitud no queda huerfana
case("I-CANCEL-PENDING-frees", "4c E4: clase llena; CANCEL_PENDING de un pendiente -> OK; un canje que antes no cabia ahora entra",
     _capw(_c6w("code_auto", "active", "pending"), "full"),
     lambda x: [(C6(profile=F.U(), code=x.code, new_id=F.U()), "CODE_INVALID"), (CancelPending(enrollment=x.E), "OK"),
                (C7(student=x.S2, klass=x.K1), "OK")],
     lambda c, x: [("cancelada", _one(c, "SELECT status||'/'||removal_reason FROM class_enrollments WHERE id=%s", x.E), "removed/rejected"),
                   ("membresia active intacta", _st(c, x.S1), "active"), ("recuento", _counted(c, x.K1), x.n0)])
case("I-CANCEL-PENDING-orphan", "4c E4: membresia pending sin otra solicitud -> tambien removed",
     lambda c: _c6w("code_with_approval", "pending", "pending")(c),
     lambda x: [(CancelPending(enrollment=x.E), "OK")],
     lambda c, x: [("membresia", _st(c, x.S1), "removed"), ("inscripcion", _one(c, "SELECT status FROM class_enrollments WHERE id=%s", x.E), "removed")])
case("I-CANCEL-PENDING-keep", "4c E4: membresia pending con OTRA solicitud pendiente -> sigue pending",
     lambda c: (lambda x: (F.add_enrollment(c, x, x.S1, x.K3, "pending"), x)[1])(_c6w("code_with_approval", "pending", "pending")(c)),
     lambda x: [(CancelPending(enrollment=x.E), "OK")],
     lambda c, x: [("membresia", _st(c, x.S1), "pending")])
case("I-CANCEL-PENDING-provisioned", "4c E4: membresia pending de un perfil provisioned (activacion pendiente) -> se conserva "
     "pending (V13)",
     lambda c: (lambda x: (setattr(x, "_enr3", F.add_enrollment(c, x, x.S1, x.K3, "pending")), x)[1])(_world(c, None, b7=True)),
     lambda x: [(CancelPending(enrollment=_one_enr(x)), "OK")],
     lambda c, x: [("membresia", _st(c, x.S1), "pending"), ("perfil", _pf(c, x.prof_S1), "provisioned")])
case("I-CANCEL-PENDING-states", "4c E4: inscripcion active -> INVALID_STATE_TRANSITION; inexistente -> NOT_FOUND",
     lambda c: _world(c, "active"),
     lambda x: [(CancelPending(enrollment=x.E), "INVALID_STATE_TRANSITION"), (CancelPending(enrollment=F.U()), "NOT_FOUND")],
     lambda c, x: [("inscripcion", _one(c, "SELECT status FROM class_enrollments WHERE id=%s", x.E), "active")])
case("I-CANCEL-PENDING-rejoin", "4c E4: tras cancelar (membresia removed) un nuevo canje sigue X3 -> pending",
     lambda c: _c6w("code_with_approval", "pending", "pending")(c),
     lambda x: [(CancelPending(enrollment=x.E), "OK"), (_c6op(x), "REACTIVATED_PENDING")],
     lambda c, x: [("membresia", _st(c, x.S1), "pending"), ("inscripcion", _efinal(c, x), "pending")])

# B5 (E6): alta aprovisionada sin clase; no ocupa plaza
case("I-B5-ok", "4c E6: B5 -> perfil provisioned + membresia pending; despues B7 la activa",
     _capw(lambda c: (lambda x: (setattr(x, "pnew", F.U()), setattr(x, "mnew", F.U()), x)[2])(_world(c, None)), "full"),
     lambda x: [(B5(org=x.org, profile=x.pnew, new_id=x.mnew), "OK")],
     lambda c, x: [("perfil", _pf(c, x.pnew), "provisioned"), ("membresia", _st(c, x.mnew), "pending"),
                   ("no ocupa plaza", _counted(c, x.K1), x.n0)])
case("I-B5-exists", "4c E6: perfil ya existente -> VALIDATION_FAILED", lambda c: _world(c, None),
     lambda x: [(B5(org=x.org, profile=x.prof_S1, new_id=x.NEW), "VALIDATION_FAILED")],
     lambda c, x: [("sin membresia", _st(c, x.NEW), None)])
case("I-B5-org", "4c E6: organizacion suspendida -> ORG_UNAVAILABLE",
     lambda c: (lambda x: (c.execute("UPDATE organizations SET status='suspended' WHERE id=%s", (x.org,)), x)[1])(_world(c, None)),
     lambda x: [(B5(org=x.org, profile=F.U(), new_id=x.NEW), "ORG_UNAVAILABLE")],
     lambda c, x: [("sin membresia", _st(c, x.NEW), None)])


# --- v0.3.8 etapa 4d: contratos de F1 (X4 + cupo excedido), C7 (H24), C1/C4 (H25, H26), C3/ARCHIVE (H26), TURN_END (X5), X6.
def _f1w(mut=None):
    """S1 con inscripcion active en K1 y actividad T1 publicada. mut(c, x) cambia el mundo antes del caso."""
    def f(c):
        x = _world(c, "active")
        if mut: mut(c, x)
        return x
    return f


_F1 = lambda x: _op(x, F1(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=x.E))
for _cid, _mut, _want, _why in (
        ("X4-susp", lambda c, x: c.execute("UPDATE memberships SET status='suspended' WHERE id=%s", (x.S1,)), "ACCOUNT_SUSPENDED", "S suspended"),
        ("X4-removed", lambda c, x: c.execute("UPDATE class_enrollments SET status='removed', removed_at=now() WHERE id=%s", (x.E,)) or
                                     c.execute("UPDATE memberships SET status='removed' WHERE id=%s", (x.S1,)), "NOT_FOUND", "S removed"),
        ("X4-org", lambda c, x: c.execute("UPDATE organizations SET status='suspended' WHERE id=%s", (x.org,)), "ORG_UNAVAILABLE", "org suspendida"),
        ("X4-enr-pending", lambda c, x: c.execute("UPDATE class_enrollments SET status='pending' WHERE id=%s", (x.E,)), "NOT_FOUND", "inscripcion pending"),
        ("X4-enr-removed", lambda c, x: c.execute("UPDATE class_enrollments SET status='removed', removed_at=now() WHERE id=%s", (x.E,)),
         "NOT_FOUND", "inscripcion removed"),
        ("X6-archived", lambda c, x: c.execute("UPDATE classes SET status='archived' WHERE id=%s", (x.K1,)), "ASSIGNMENT_UNAVAILABLE", "clase archivada"),
        ("X4-draft", lambda c, x: c.execute("UPDATE assignments SET status='draft' WHERE id=%s", (x.T1,)), "ASSIGNMENT_UNAVAILABLE", "actividad en borrador"),
        ("X4-org-and-susp", lambda c, x: (c.execute("UPDATE organizations SET status='suspended' WHERE id=%s", (x.org,)),
                                          c.execute("UPDATE memberships SET status='suspended' WHERE id=%s", (x.S1,))),
         "ACCOUNT_SUSPENDED", "orden: la cuenta (paso 2) va antes que la organizacion (paso 3)"),
        ("X4-susp-and-archived", lambda c, x: (c.execute("UPDATE classes SET status='archived' WHERE id=%s", (x.K1,)),
                                               c.execute("UPDATE memberships SET status='suspended' WHERE id=%s", (x.S1,))),
         "ACCOUNT_SUSPENDED", "orden: la cuenta va antes que la clase")):
    case(f"F1-{_cid}", f"4d X4/X6: {_why} -> {_want}, sin escrituras", _f1w(_mut), (lambda x, _want=_want: [(_F1(x), _want)]),
         lambda c, x: [("turnos", _turns(c, x.S1), 0),
                       ("conversaciones", _one(c, "SELECT count(*) FROM conversations WHERE student_membership_id=%s", x.S1), 0)])
# Cupo excedido (ENMIENDA 4c E2, respuesta 2): los mensajes se bloquean hasta volver al limite o pagar
def _cancelled_pack(c, K, seats=1):
    """Historia realista del exceso: un paquete que existio y se cancelo (V11 acota con TODOS los paquetes)."""
    c.execute("INSERT INTO class_seat_packs (id, class_id, seats, status) VALUES (%s,%s,%s,'cancelled')", (F.U(), K, seats))


def _over(c, x):
    c.execute("UPDATE classes SET seat_base=0 WHERE id=%s", (x.K1,)); _cancelled_pack(c, x.K1)   # 1 inscrita > 0 plazas
case("F1-CAP-over", "4c respuesta 2 / 4d: clase POR ENCIMA del limite -> ENTITLEMENT_LIMIT (class_over_capacity), sin turno",
     _f1w(_over), lambda x: [(_F1(x), "ENTITLEMENT_LIMIT")],
     lambda c, x: [("motivo", x.op.reason, "class_over_capacity"), ("turnos", _turns(c, x.S1), 0)])
case("F1-CAP-at-limit", "4d: clase JUSTO en el limite (recuento = limite) -> OK (solo bloquea por encima)",
     _f1w(lambda c, x: c.execute("UPDATE classes SET seat_base=1 WHERE id=%s", (x.K1,))),
     lambda x: [(_F1(x), "OK")], lambda c, x: [("turnos", _turns(c, x.S1), 1)])
case("F1-CAP-pending-counts", "4d: un pendiente cuenta para el exceso (1 active + 1 pending con limite 1) -> bloqueado",
     _f1w(lambda c, x: (F.add_enrollment(c, x, x.S2, x.K1, "pending"), c.execute("UPDATE classes SET seat_base=1 WHERE id=%s", (x.K1,)),
                        _cancelled_pack(c, x.K1))),
     lambda x: [(_F1(x), "ENTITLEMENT_LIMIT")], lambda c, x: [("turnos", _turns(c, x.S1), 0)])
case("F1-CAP-recovered-pack", "4d: por encima del limite, ADD_SEATS -> los mensajes vuelven", _f1w(_over),
     lambda x: [(F1(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=x.E), "ENTITLEMENT_LIMIT"),
                (AddSeats(klass=x.K1, seats=5), "OK"), (_F1(x), "OK")],
     lambda c, x: [("turnos", _turns(c, x.S1), 1)])
case("F1-CAP-recovered-cancel", "4d: por encima del limite, el profesor cancela un pendiente -> los mensajes vuelven",
     _f1w(lambda c, x: (setattr(x, "E2", F.add_enrollment(c, x, x.S2, x.K1, "pending")),
                        c.execute("UPDATE classes SET seat_base=1 WHERE id=%s", (x.K1,)), _cancelled_pack(c, x.K1))),
     lambda x: [(F1(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=x.E), "ENTITLEMENT_LIMIT"),
                (CancelPending(enrollment=x.E2), "OK"), (_F1(x), "OK")],
     lambda c, x: [("turnos", _turns(c, x.S1), 1)])
case("F1-CAP-pack-expired", "4d: el paquete que mantenia el cupo vence (frontera expires_at = t) -> bloqueado",
     _f1w(lambda c, x: (c.execute("UPDATE classes SET seat_base=0 WHERE id=%s", (x.K1,)),
                        setattr(x, "pack", F.U()),
                        c.execute("INSERT INTO class_seat_packs (id, class_id, seats, status, expires_at) VALUES "
                                  "(%s,%s,1,'active', now() + interval '1 hour')", (x.pack, x.K1)))),
     lambda x: [(F1(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=x.E), "OK"),
                (SetClock("SELECT expires_at FROM class_seat_packs WHERE id=%s", (x.pack,)), "CLOCK"), (_F1(x), "ENTITLEMENT_LIMIT")],
     lambda c, x: [("turnos (solo el primero)", _turns(c, x.S1), 1)])
case("F1-CAP-null", "4d: clase sin limite configurado (seat_base NULL) -> F1 no bloquea (decision: el error de configuracion "
     "se informa en las altas, INTERNAL)", _f1w(lambda c, x: c.execute("UPDATE classes SET seat_base=NULL WHERE id=%s", (x.K1,))),
     lambda x: [(_F1(x), "OK")], lambda c, x: [("turnos", _turns(c, x.S1), 1)])

# C7 (H24): la organizacion se compara antes que el estado
case("H24-C7-missing", "4d H24: clase inexistente -> NOT_FOUND", lambda c: _world(c, None),
     lambda x: [(C7(student=x.S1, klass=F.U()), "NOT_FOUND")], lambda c, x: [("inscripciones", _nenr(c, x.S1), 0)])
case("H24-C7-foreign-active", "4d H24: clase ajena activa -> el mismo NOT_FOUND", lambda c: _world(c, None, org_b=True),
     lambda x: [(C7(student=x.S1, klass=x.KB), "NOT_FOUND")], lambda c, x: [("inscripciones", _nenr(c, x.S1), 0)])
case("H24-C7-foreign-archived", "4d H24: clase ajena ARCHIVADA -> el mismo NOT_FOUND (no revela el estado)",
     lambda c: (lambda x: (c.execute("UPDATE classes SET status='archived' WHERE id=%s", (x.KB,)), x)[1])(_world(c, None, org_b=True)),
     lambda x: [(C7(student=x.S1, klass=x.KB), "NOT_FOUND")], lambda c, x: [("inscripciones", _nenr(c, x.S1), 0)])
case("H24-C7-own-archived", "4d H24: clase propia archivada -> CLASS_ARCHIVED", lambda c: _world(c, None),
     lambda x: [(C7(student=x.S1, klass=x.K2), "CLASS_ARCHIVED")], lambda c, x: [("inscripciones", _nenr(c, x.S1), 0)])

# C1 / C4 (H25, H26)
case("H25-C1-foreign-teacher", "4d H25: C1 con un profesor de OTRA organizacion -> TEACHER_INVALID", lambda c: _world(c, None, org_b=True),
     lambda x: [(C1(org=x.org, teacher=x.TB, new_class=x.NEW), "TEACHER_INVALID")],
     lambda c, x: [("clase no creada", _one(c, "SELECT count(*) FROM classes WHERE id=%s", x.NEW), 0)])
case("H25-C1-ok", "4d H25: control positivo", lambda c: _world(c, None),
     lambda x: [(C1(org=x.org, teacher=x.P1, new_class=x.NEW), "OK")],
     lambda c, x: [("clase", _one(c, "SELECT status FROM classes WHERE id=%s", x.NEW), "active")])
case("H25-C1-student", "4d: C1 con una membresia de estudiante -> TEACHER_INVALID", lambda c: _world(c, None),
     lambda x: [(C1(org=x.org, teacher=x.S1, new_class=x.NEW), "TEACHER_INVALID")],
     lambda c, x: [("clase no creada", _one(c, "SELECT count(*) FROM classes WHERE id=%s", x.NEW), 0)])
def _xmin(c, K):
    return _one(c, "SELECT xmin::text FROM classes WHERE id=%s", K)
case("H25-C4-foreign-teacher", "4d H25: C4 a un profesor de OTRA organizacion -> TEACHER_INVALID", lambda c: _world(c, None, org_b=True),
     lambda x: [(C4(new_teacher=x.TB, klass=x.K1), "TEACHER_INVALID")],
     lambda c, x: [("titular", str(_one(c, "SELECT teacher_membership_id FROM classes WHERE id=%s", x.K1)), str(x.P1))])
case("H26-C4-idem", "4d H26: C4 al titular actual -> ALREADY_ASSIGNED, SIN escrituras (xmin intacto)",
     lambda c: (lambda x: (setattr(x, "xm", _xmin(c, x.K1)), x)[1])(_world(c, None)),
     lambda x: [(C4(new_teacher=x.P1, klass=x.K1), "ALREADY_ASSIGNED")],
     lambda c, x: [("fila de la clase sin reescribir", _xmin(c, x.K1), x.xm)])
case("H26-C4-missing", "4d: C4 sobre una clase inexistente -> NOT_FOUND", lambda c: _world(c, None),
     lambda x: [(C4(new_teacher=x.PM, klass=F.U()), "NOT_FOUND")], lambda c, x: [])
case("H26-C4-archived-ok", "4d: una clase archivada se puede reasignar -> OK", lambda c: _world(c, None),
     lambda x: [(C4(new_teacher=x.P1, klass=x.K2), "OK")],
     lambda c, x: [("titular", str(_one(c, "SELECT teacher_membership_id FROM classes WHERE id=%s", x.K2)), str(x.P1))])

# C3 / ARCHIVE (H26)
for _opn, _mk, _k_state in (("C3", lambda x, T, K: C3(teacher=T, klass=K), "archived"), ("ARCHIVE", lambda x, T, K: ArchiveClass(teacher=T, klass=K), "active")):
    _other = "active" if _k_state == "archived" else "archived"
    def _w26(st):
        return lambda c: (lambda x: (c.execute("UPDATE classes SET status=%s WHERE id=%s", (st, x.K1)), setattr(x, "xm", _xmin(c, x.K1)), x)[2])(
            _world(c, None, org_b=True))
    case(f"H26-{_opn}-ok", f"4d H26: {_opn} por el titular sobre K1 {_k_state} -> OK", _w26(_k_state),
         (lambda x, _mk=_mk: [(_mk(x, x.P1, x.K1), "OK")]),
         (lambda c, x, _other=_other: [("K1", _one(c, "SELECT status FROM classes WHERE id=%s", x.K1), _other)]))
    case(f"H26-{_opn}-ist", f"4d H26: {_opn} sobre K1 ya {_other} -> INVALID_STATE_TRANSITION, sin OK vacio ni escritura", _w26(_other),
         (lambda x, _mk=_mk: [(_mk(x, x.P1, x.K1), "INVALID_STATE_TRANSITION")]),
         lambda c, x: [("fila sin reescribir", _xmin(c, x.K1), x.xm)])
    case(f"H26-{_opn}-forbidden", f"4d H26: {_opn} por otro profesor de la organizacion -> FORBIDDEN", _w26(_k_state),
         (lambda x, _mk=_mk: [(_mk(x, x.PM, x.K1), "FORBIDDEN")]),
         (lambda c, x, _k_state=_k_state: [("K1", _one(c, "SELECT status FROM classes WHERE id=%s", x.K1), _k_state)]))
    case(f"H26-{_opn}-foreign", f"4d H26: {_opn} sobre una clase de otra organizacion -> NOT_FOUND (no FORBIDDEN: no revela)",
         _w26(_k_state), (lambda x, _mk=_mk: [(_mk(x, x.P1, x.KB), "NOT_FOUND")]),
         lambda c, x: [("KB", _one(c, "SELECT status FROM classes WHERE id=%s", x.KB), "active")])
    case(f"H26-{_opn}-missing", f"4d H26: {_opn} sobre una clase inexistente -> NOT_FOUND", _w26(_k_state),
         (lambda x, _mk=_mk: [(_mk(x, x.P1, F.U()), "NOT_FOUND")]), lambda c, x: [])
    case(f"H26-{_opn}-teacher-invalid", f"4d H26: {_opn} por una membresia de estudiante -> TEACHER_INVALID", _w26(_k_state),
         (lambda x, _mk=_mk: [(_mk(x, x.S1, x.K1), "TEACHER_INVALID")]),
         (lambda c, x, _k_state=_k_state: [("K1", _one(c, "SELECT status FROM classes WHERE id=%s", x.K1), _k_state)]))

# TURN_END (X5)
case("X5-expired-status", "4d X5: turno ya marcado expired (J-expire gano) -> TURN_EXPIRED", lambda c: (lambda x: (
        c.execute("UPDATE help_turns SET status='expired' WHERE id=%s", (x.t,)), x)[1])(_turn(c, "now() - interval '1 second'")),
     lambda x: [(TurnTerminator(conversation=x.cv, turn=x.t), "TURN_EXPIRED")],
     lambda c, x: [("turno", _one(c, "SELECT status FROM help_turns WHERE id=%s", x.t), "expired")])
case("X5-missing", "4d X5: turno inexistente -> NOT_FOUND", lambda c: _turn(c, "now() + interval '10 minutes'"),
     lambda x: [(TurnTerminator(conversation=x.cv, turn=F.U()), "NOT_FOUND")], lambda c, x: [])
case("X5-boundary", "4d X5: turno con expires_at = t -> TURN_EXPIRED (vencido si expires_at <= t)",
     lambda c: _turn(c, "now() + interval '1 hour'"),
     lambda x: [(SetClock("SELECT expires_at FROM help_turns WHERE id=%s", (x.t,)), "CLOCK"),
                (TurnTerminator(conversation=x.cv, turn=x.t), "TURN_EXPIRED")],
     lambda c, x: [("turno", _one(c, "SELECT status FROM help_turns WHERE id=%s", x.t), "reserved")])

def _orgs(x):
    return [x.org] + ([x.orgB] if hasattr(x, "orgB") else [])


def run_case(rig, cs, it):
    rec = dict(kind="integrity", scenario=cs["id"], order="-", iteration=it, defect=cs["defect"], status=PASS, failures=[],
               inconclusive=[], sqlstates=[], steps=[])
    try:
        with rig.fx.transaction():
            x = cs["setup"](rig.fx)
        if cs.get("inject"):
            from . import install
            rec["injection"] = install.inject_corruption(rig.schema, cs["inject"](x))
        for op, want in cs["steps"](x):
            op.label_steps = False
            r = rig.s1.submit(op.run_all).result(60)
            rec["steps"].append(dict(op=op.name, result=r["result"], expected=want, sqlstate=r["sqlstate"], enrollment_result=r.get("enrollment_result")))
            if r["sqlstate"]:
                rec["sqlstates"].append(r["sqlstate"]); rec["failures"].append(f"sqlstate:{r['sqlstate']} en {op.name} ({r['error']})")
            elif r["result"] != want:
                rec["failures"].append(f"result_mismatch:{op.name} devolvio {r['result']}, esperado {want}")
        for what, got, want in cs["checks"](rig.fx, x):
            if (str(got) if got is not None else None) != (str(want) if want is not None else None):
                rec["failures"].append(f"post:{what}={got}, esperado {want}")
        tot = {}
        for o in _orgs(x):
            for k, n in verify.v_summary(verify.run_v(rig.fx, org=o)).items():
                tot[k] = tot.get(k, 0) + n
        want_v = {k: cs.get("expect_v", {}).get(k, 0) for k in tot}
        if tot != want_v:
            rec["failures"].append(f"invariant:{ {k: v for k, v in tot.items() if v} } esperado { {k: v for k, v in want_v.items() if v} }")
    except Exception as e:
        rec["inconclusive"].append(f"error del arnes: {type(e).__name__}: {e}")
        rec["traceback"] = traceback.format_exc()[-1500:]
        try: rig.recover()
        except Exception: pass
    finally:
        try: rig.s1.submit(lambda c: c.execute("SELECT set_config('pocg.fixed_clock', '', false)")).result(30)   # SetClock
        except Exception: pass
        try: rig.reset()
        except Exception as e: rec["inconclusive"].append(f"reset fallido: {e}")
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    return rec
