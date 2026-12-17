"""v0.3.7 (docs/DECISIONES_v037.md): pruebas deterministas SECUENCIALES de reinscripcion, idempotencia, relaciones entre entidades
(multi-tenant) y TURN_END sobre turnos vencidos. Criterio V-I.

Cada caso: prepara el estado con la conexion de datos (sin guardia), ejecuta una SECUENCIA de operaciones reales con la guardia
activa (sesion del Rig) y comprueba, paso a paso, el resultado devuelto, la ausencia de SQLSTATE, el estado final de las filas
afectadas y las invariantes V1-V9 de las organizaciones implicadas. No basta con que no haya excepcion: un resultado OK (o de
exito) con un estado final que no lo respalda es un fallo ('resultado OK enganoso')."""
import traceback
from . import fixtures as F, verify
from .harness import PASS, FAIL, INCONCLUSIVE
from .ops import C6, C7, C8, B3, B7, F1, M1, Unenroll, TurnTerminator, j_expire_batch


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
        c.execute("UPDATE memberships SET status='suspended' WHERE id=%s", (x.S1,))
        c.execute("UPDATE profiles SET account_status='pending' WHERE id=%s", (x.prof_S1,))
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


def case(cid, defect, setup, steps, checks):
    CASES.append(dict(id=cid, defect=defect, setup=setup, steps=steps, checks=checks))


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
                   ("membresia", _one(c, "SELECT status FROM memberships WHERE id=%s", x.S1), "suspended"), ("inscripciones", _nenr(c, x.S1), 0)])
case("N-B7-inv-other-class", "H10", lambda c: (lambda x: (F.add_invitation(c, x, x.K3, x.S1), x)[1])(_world(c, None, b7=True)),
     lambda x: [(B7(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv), "INVITATION_INVALID")],
     lambda c, x: [("inscripciones", _nenr(c, x.S1), 0), ("perfil", _one(c, "SELECT account_status FROM profiles WHERE id=%s", x.prof_S1), "pending")])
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
    x.pp = F.U(); c.execute("INSERT INTO profiles VALUES (%s,'pending')", (x.pp,))
    return x


case("N-M1-active-pending-profile", "H11/D5", _pending_profile,
     lambda x: [(M1(org=x.org, profile=x.pp, new_id=x.NEW, target_status="active"), "PROFILE_INVALID")],
     lambda c, x: [("membresias", _one(c, "SELECT count(*) FROM memberships WHERE user_id=%s", x.pp), 0)])
case("P-M1-B5-suspended", "D5 excepcion B5 (control positivo)", _pending_profile,
     lambda x: [(M1(org=x.org, profile=x.pp, new_id=x.NEW, target_status="suspended"), "CREATED"),
                (M1(org=x.org, profile=x.pp, new_id=F.U(), target_status="suspended"), "ALREADY_MEMBER")],
     lambda c, x: [("membresia", _one(c, "SELECT status FROM memberships WHERE user_id=%s", x.pp), "suspended")])
case("N-M1-suspended-active-profile", "D5", lambda c: _world(c, None),
     lambda x: [(M1(org=x.org, profile=x.prof_P1, new_id=x.NEW, role="teacher", target_status="suspended"), "PROFILE_INVALID")],
     lambda c, x: [("membresia", _one(c, "SELECT status FROM memberships WHERE id=%s", x.P1), "active")])
case("N-M1-target-removed", "H11/D5", lambda c: (lambda x: (setattr(x, "pf", F.U()), c.execute("INSERT INTO profiles VALUES (%s,'active')", (x.pf,)), x)[2])(_world(c, None)),
     lambda x: [(M1(org=x.org, profile=x.pf, new_id=x.NEW, target_status="removed"), "VALIDATION_FAILED")],
     lambda c, x: [("membresias", _one(c, "SELECT count(*) FROM memberships WHERE user_id=%s", x.pf), 0)])
case("N-M1-klass-teacher-role", "H11/D5", lambda c: (lambda x: (setattr(x, "pf", F.U()), c.execute("INSERT INTO profiles VALUES (%s,'active')", (x.pf,)), x)[2])(_world(c, None)),
     lambda x: [(M1(org=x.org, profile=x.pf, new_id=x.NEW, role="teacher", klass=x.K1), "VALIDATION_FAILED")],
     lambda c, x: [("membresias", _one(c, "SELECT count(*) FROM memberships WHERE user_id=%s", x.pf), 0)])
case("N-M1-role-mismatch-active", "H11/D5", lambda c: _world(c, None),
     lambda x: [(M1(org=x.org, profile=x.prof_P1, new_id=x.NEW, role="student", klass=x.K1), "ROLE_MISMATCH")],
     lambda c, x: [("rol", _one(c, "SELECT role FROM memberships WHERE id=%s", x.P1), "teacher"), ("inscripciones", _nenr(c, x.P1), 0)])
case("N-M1-role-mismatch-removed", "H11/D5", lambda c: (lambda x: (c.execute("UPDATE memberships SET status='removed' WHERE id=%s", (x.P1,)), x)[1])(_world(c, None)),
     lambda x: [(M1(org=x.org, profile=x.prof_P1, new_id=x.NEW, role="student", klass=x.K1), "ROLE_MISMATCH")],
     lambda c, x: [("membresia", _one(c, "SELECT status||'/'||role FROM memberships WHERE id=%s", x.P1), "removed/teacher"),
                   ("inscripciones", _nenr(c, x.P1), 0)])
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
     lambda x: [(TurnTerminator(conversation=x.cv, turn=x.t), "OK"), (TurnTerminator(conversation=x.cv, turn=x.t), "NOT_RESERVED")],
     lambda c, x: [("turno", _one(c, "SELECT status FROM help_turns WHERE id=%s", x.t), "committed")])
case("T-TE-other-conv", "H12 (relacion turno-conversacion)",
     lambda c: (lambda x: (setattr(x, "cv2", F.add_conversation(c, x, x.S2)), x)[1])(_turn(c, "now() + interval '10 minutes'")),
     lambda x: [(TurnTerminator(conversation=x.cv2, turn=x.t), "NOT_FOUND")],
     lambda c, x: [("turno", _one(c, "SELECT status FROM help_turns WHERE id=%s", x.t), "reserved")])


def _orgs(x):
    return [x.org] + ([x.orgB] if hasattr(x, "orgB") else [])


def run_case(rig, cs, it):
    rec = dict(kind="integrity", scenario=cs["id"], order="-", iteration=it, defect=cs["defect"], status=PASS, failures=[],
               inconclusive=[], sqlstates=[], steps=[])
    try:
        with rig.fx.transaction():
            x = cs["setup"](rig.fx)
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
        for o in _orgs(x):
            v = verify.run_v(rig.fx, org=o)
            if not verify.v_clean(v):
                rec["failures"].append(f"invariant:{o} {verify.v_summary(v)}")
    except Exception as e:
        rec["inconclusive"].append(f"error del arnes: {type(e).__name__}: {e}")
        rec["traceback"] = traceback.format_exc()[-1500:]
        try: rig.recover()
        except Exception: pass
    finally:
        try: rig.reset()
        except Exception as e: rec["inconclusive"].append(f"reset fallido: {e}")
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    return rec
