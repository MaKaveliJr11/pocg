"""Cobertura del protocolo de bloqueos de aviso (mecanismo `advisory`) — verificaciones pedidas el 2026-12-16 08:05.

1. SPEC: matriz operacion -> (rango, modo, recurso) transcrita de C.5 (secuencias de bloqueo del plan), NO extraida de ops.py,
   para que la comparacion con lo que el codigo realmente toma no sea tautologica. docs/COBERTURA_ADVISORY.md la explica.
2. Auditoria (pg_locks): cada operacion se ejecuta en una sesion real; en su punto de retencion (todos sus bloqueos tomados) se lee
   pg_locks de esa sesion y se compara con SPEC (recurso a recurso, modo suficiente). Tras COMMIT/ROLLBACK no debe quedar ninguno.
   Prueba negativa: la misma operacion omitiendo CADA rango de SPEC debe ser detectada por la auditoria, y por la guardia de
   escritura (sql/guard_advisory.sql, SQLSTATE PX001) cuando ese rango protege una escritura (GUARD_EXPECTED).
   Exhaustividad: toda subclase de Op de pocg/ops.py debe tener entrada en SPEC; ninguna fuente usa bloqueos de aviso de SESION.
3. Naturaleza transaccional (TX-1..TX-9): liberacion tras COMMIT, ROLLBACK, error, excepcion de una operacion, subtransaccion,
   cancelacion en espera y en ejecucion, terminacion; contraste con bloqueos de sesion.
4. Colisiones (COL-0..COL-4): pares de uuid con la misma clave de 32 bits encontrados por busqueda determinista (semilla);
   demuestran que una colision solo ANADE contencion (nunca quita exclusion), que los espacios de nombres por tabla aislan, que una
   colision dentro de un paso no rompe la exclusion (CON-39-col) y que el orden por clave evita interbloqueos.
Solo aplica al mecanismo `advisory`; con `rows`/`gate` los bloqueos de fila no son visibles en pg_locks (se cubren con mutaciones)."""
import array, hashlib, os, random, re, threading, time, traceback, uuid
import psycopg
from . import pgconn
from . import config, db, det, fixtures as F, verify, ops as OPS
from .harness import PASS, FAIL, INCONCLUSIVE, ROOT
from .ops import E8a, C1, C3, C4, C6, C7, C8, B3, B7, F1, M1, TurnTerminator, ArchiveClass, Unenroll, ReadPoll, Op, TABLE_NS, SLOT_NS, RevokeInvitation, OrgUpdate, RevokeCode, AddSeats, CancelSeats, CancelPending, B5
from .scenarios import Scn, p39, BY_ID

# ------------------------------------------------------------------ 1. matriz (de C.5)
# recurso: nombre de un resolutor (abajo). modo: C (compartido) / X (exclusivo).
SPEC = {
    "E8a_student": [("R3", "X", "member"), ("R4", "C", "classes_of_member"), ("R6", "X", "invitations_of_member"),
                    ("R7", "X", "enrollments_of_member")],
    "E8a_teacher": [("R3", "X", "member"), ("R6", "X", "invitations_of_member")],
    "C1": [("R1", "C", "org"), ("R3", "C", "teacher")],
    "C3": [("R3", "C", "teacher"), ("R4", "X", "klass")],
    "C4": [("R3", "C", "new_teacher"), ("R4", "X", "klass")],
    # v0.3.8 (DISENO_v038 §12.1): C6(profile, code): R1 C -> R2 C -> ranura X -> R3 X (viva + nueva) -> R4 C -> R6 X -> R7 X
    # v0.3.8 4b: los recursos de C6 se derivan del codigo (clase y organizacion inmutables) y del actor (profile, o el user_id de
    # student en las llamadas de compatibilidad), como hace la propia operacion
    "C6": [("R1", "C", "c6_org"), ("R2", "C", "c6_profile"), ("R3S", "X", "c6_slot"), ("R3", "X", "c6_members"), ("R4", "C", "c6_klass"),
           ("R4K", "X", "c6_cap"), ("R6", "X", "code")],
    "C7": [("R3", "C", "student"), ("R4", "C", "klass"), ("R4K", "X", "cap")],   # 4c: R4^2 X
    "C8": [("R2", "C", "profile_of_student"), ("R3", "X", "student"), ("R4", "C", "klass"), ("R7", "X", "enrollment")],   # v0.3.8 DA-1
    "B3": [("R1", "C", "org"), ("R3", "X", "student"), ("R4", "C", "klass"), ("R4K", "X", "cap"), ("R6", "X", "invitation")],
    "B7": [("R1", "C", "org_of_student"), ("R2", "X", "profile"), ("R3", "X", "student"), ("R4", "C", "klass"),
           ("R4K", "X", "cap"), ("R6", "X", "invitation")],   # v0.3.8 DA-3: R1 C de la organizacion de S
    "F1": [("R1", "C", "org"), ("R3", "C", "student"), ("R4", "C", "klass"), ("R5", "C", "assignment"),
           ("R7", "C", "enrollment"), ("R8", "X", "conversation_of")],
    # auxiliares de la mezcla (no son operaciones del plan, pero crean o cambian P1/P2)
    "ARCHIVE": [("R3", "C", "teacher"), ("R4", "X", "klass")],
    "UNENROLL": [("R3", "C", "student"), ("R4", "C", "klass"), ("R7", "X", "enrollment")],
    "TURN_END": [("R8", "X", "conversation"), ("R9", "X", "turn")],
    # K-2 (v0.3.6): alta/reactivacion de membresia (docs/DECISIONES_v036.md §2.2). R3S = ranura (organizacion, usuario), R3 sub 0.
    # v0.3.7 (docs/DECISIONES_v037.md §3): M1 toma R2 C del perfil (D5: el estado del perfil decide active/suspended).
    "M1": [("R1", "C", "org"), ("R2", "C", "profile"), ("R3S", "X", "slot"), ("R3", "X", "m1_members")],
    "M1_class": [("R1", "C", "org"), ("R2", "C", "profile"), ("R3S", "X", "slot"), ("R3", "X", "m1_members"), ("R4", "C", "klass"),
                 ("R4K", "X", "cap")],
    "F7": [("R3", "C", "student"), ("R4", "C", "klass")],
    # v0.3.7: rutas de REACTIVACION de una inscripcion retirada. Mismos bloqueos que la ruta de alta + R7 X de la fila (clase,
    # estudiante) existente, descubierta sin bloquear y bloqueada por id antes de HOLD (el id es unico, inmutable y no se borra).
    "C6_re": [("R1", "C", "c6_org"), ("R2", "C", "c6_profile"), ("R3S", "X", "c6_slot"), ("R3", "X", "c6_members"),
              ("R4", "C", "c6_klass"), ("R4K", "X", "c6_cap"), ("R6", "X", "code"), ("R7", "X", "c6_pair")],
    "REVOKE_CODE": [("R6", "X", "code")],   # v0.3.8 DA-5
    "C7_re": [("R3", "C", "student"), ("R4", "C", "klass"), ("R4K", "X", "cap"), ("R7", "X", "pair_enrollment")],
    "B3_re": [("R1", "C", "org"), ("R3", "X", "student"), ("R4", "C", "klass"), ("R4K", "X", "cap"), ("R6", "X", "invitation"),
              ("R7", "X", "pair_enrollment")],
    "B7_re": [("R1", "C", "org_of_student"), ("R2", "X", "profile"), ("R3", "X", "student"), ("R4", "C", "klass"),
              ("R4K", "X", "cap"), ("R6", "X", "invitation"), ("R7", "X", "pair_enrollment")],
    # v0.3.8 auxiliares: REVOKE_INV (DA-2) y ORG_UPDATE
    "REVOKE_INV": [("R6", "X", "invitation")],
    "ORG_UPDATE": [("R1", "X", "org")],
    "M1_class_re": [("R1", "C", "org"), ("R2", "C", "profile"), ("R3S", "X", "slot"), ("R3", "X", "m1_members"), ("R4", "C", "klass"),
                    ("R4K", "X", "cap"), ("R7", "X", "m1_pair_enrollments")],
    # v0.3.8 etapa 4c (ENMIENDA E3, E4, E6). R4K = R4 sub 2 = clave de capacidad de la clase.
    "ADD_SEATS": [("R4", "C", "klass"), ("R4K", "X", "cap")],
    "CANCEL_SEATS": [("R4K", "X", "pack_cap")],
    "CANCEL_PENDING": [("R2", "C", "enr_profile"), ("R3", "X", "enr_student"), ("R4", "C", "enr_class"), ("R7", "X", "enrollment")],
    "B5": [("R1", "C", "org"), ("R2", "X", "profile"), ("R3S", "X", "slot"), ("R3", "X", "new_member")],
}
OP_CLASS = {"E8a_student": E8a, "E8a_teacher": E8a, "C1": C1, "C3": C3, "C4": C4, "C6": C6, "C7": C7, "C8": C8, "B3": B3,
            "B7": B7, "F1": F1, "ARCHIVE": ArchiveClass, "UNENROLL": Unenroll, "TURN_END": TurnTerminator, "F7": ReadPoll,
            "M1": M1, "M1_class": M1, "C6_re": C6, "C7_re": C7, "B3_re": B3, "B7_re": B7, "M1_class_re": M1,
            "REVOKE_INV": RevokeInvitation, "ORG_UPDATE": OrgUpdate, "REVOKE_CODE": RevokeCode,
            "ADD_SEATS": AddSeats, "CANCEL_SEATS": CancelSeats, "CANCEL_PENDING": CancelPending, "B5": B5}
EXPECTED_RESULT = {"E8a_student": "ANONYMIZED", "E8a_teacher": "ANONYMIZED", "M1": "CREATED", "M1_class": "CREATED/CREATED",
                   "C6_re": "REACTIVATED_PENDING", "C7_re": "REACTIVATED", "B3_re": "REACTIVATED", "B7_re": "REACTIVATED",
                   "M1_class_re": "ALREADY_MEMBER/REACTIVATED"}   # resto: OK
# (operacion, rango) cuya omision DEBE detectar la guardia de escritura (el rango protege una escritura de esa operacion).
# El resto de rangos protegen lecturas/orden (p. ej. E8a R4 C frente a C3); su omision la detecta la auditoria.
GUARD_EXPECTED = {
    ("E8a_student", "R3"), ("E8a_student", "R7"), ("E8a_teacher", "R3"),
    ("C1", "R1"), ("C1", "R3"), ("C3", "R3"), ("C3", "R4"), ("C4", "R3"), ("C4", "R4"),
    ("C6", "R3"), ("C6", "R4"), ("C6", "R6"), ("C7", "R3"), ("C7", "R4"), ("C8", "R3"), ("C8", "R7"),
    ("B3", "R3"), ("B3", "R4"), ("B3", "R6"), ("B7", "R2"), ("B7", "R3"), ("B7", "R4"), ("B7", "R6"),
    ("F1", "R3"), ("F1", "R8"), ("ARCHIVE", "R3"), ("ARCHIVE", "R4"), ("UNENROLL", "R3"), ("UNENROLL", "R7"),
    ("TURN_END", "R9"),
    ("M1", "R1"), ("M1", "R3S"), ("M1", "R3"), ("M1_class", "R1"), ("M1_class", "R3S"), ("M1_class", "R3"), ("M1_class", "R4"),
    # v0.3.7: R2 protege el INSERT de memberships (D5); la reactivacion de una inscripcion exige R7 X, R3 y R4 (guardia)
    ("M1", "R2"), ("M1_class", "R2"),
    ("C6_re", "R3"), ("C6_re", "R4"), ("C6_re", "R6"), ("C6_re", "R7"), ("C7_re", "R3"), ("C7_re", "R4"), ("C7_re", "R7"),
    ("B3_re", "R3"), ("B3_re", "R4"), ("B3_re", "R6"), ("B3_re", "R7"),
    ("B7_re", "R2"), ("B7_re", "R3"), ("B7_re", "R4"), ("B7_re", "R6"), ("B7_re", "R7"),
    ("M1_class_re", "R3"), ("M1_class_re", "R4"), ("M1_class_re", "R7"),
    ("REVOKE_INV", "R6"), ("ORG_UPDATE", "R1"), ("REVOKE_CODE", "R6"),
    # v0.3.8 4c: R4^2 X protege el alta contada de una inscripcion y las escrituras de paquetes
    ("C6", "R4K"), ("C6_re", "R4K"), ("C7", "R4K"), ("C7_re", "R4K"), ("B3", "R4K"), ("B3_re", "R4K"), ("B7", "R4K"), ("B7_re", "R4K"),
    ("M1_class", "R4K"), ("M1_class_re", "R4K"), ("ADD_SEATS", "R4"), ("ADD_SEATS", "R4K"), ("CANCEL_SEATS", "R4K"),
    ("CANCEL_PENDING", "R3"), ("CANCEL_PENDING", "R7"), ("B5", "R1"), ("B5", "R2"), ("B5", "R3S"), ("B5", "R3"),   # v0.3.8: R6 X protege el UPDATE de invitations; R1 X el de organizations
}
# Escrituras DECLARADAS por operacion (tabla, operacion). v0.3.6: la auditoria D6 (tools/xaudit_dynamic.py) las contrasta con las
# escrituras REGISTRADAS por un disparador instalado desde el catalogo (fuente independiente de SPEC).
WRITES = {
    "E8a_student": {("class_enrollments", "UPDATE"), ("memberships", "UPDATE")}, "E8a_teacher": {("memberships", "UPDATE")},
    "C1": {("classes", "INSERT")}, "C3": {("classes", "UPDATE")}, "C4": {("classes", "UPDATE")},
    "C6": {("class_enrollments", "INSERT"), ("class_join_codes", "UPDATE"), ("memberships", "INSERT"), ("memberships", "UPDATE")},
    "C7": {("class_enrollments", "INSERT")},
    "C8": {("class_enrollments", "UPDATE"), ("memberships", "UPDATE")},   # v0.3.8: C8 activa S si esta pending (C8-2)
    "B3": {("class_enrollments", "INSERT"), ("invitations", "UPDATE")},
    "B7": {("profiles", "UPDATE"), ("memberships", "UPDATE"), ("class_enrollments", "INSERT"), ("invitations", "UPDATE")},
    "F1": {("conversations", "INSERT"), ("help_turns", "INSERT")}, "ARCHIVE": {("classes", "UPDATE")},
    "UNENROLL": {("class_enrollments", "UPDATE")}, "TURN_END": {("help_turns", "UPDATE")}, "F7": set(),
    "M1": {("memberships", "INSERT"), ("memberships", "UPDATE")},
    "M1_class": {("memberships", "INSERT"), ("memberships", "UPDATE"), ("class_enrollments", "INSERT")},
    # v0.3.7: la reactivacion de inscripciones es un UPDATE de class_enrollments
    "C6_re": {("class_enrollments", "UPDATE"), ("class_join_codes", "UPDATE"), ("memberships", "UPDATE")}, "C7_re": {("class_enrollments", "UPDATE")},
    "B3_re": {("class_enrollments", "UPDATE"), ("invitations", "UPDATE")},
    "B7_re": {("profiles", "UPDATE"), ("memberships", "UPDATE"), ("class_enrollments", "UPDATE"), ("invitations", "UPDATE")},
    "M1_class_re": {("memberships", "UPDATE"), ("class_enrollments", "UPDATE")},   # D6 (v0.3.7) detecto la omision del UPDATE de memberships
    "REVOKE_INV": {("invitations", "UPDATE")}, "ORG_UPDATE": {("organizations", "UPDATE")},
    "REVOKE_CODE": {("class_join_codes", "UPDATE")},
    "ADD_SEATS": {("class_seat_packs", "INSERT")}, "CANCEL_SEATS": {("class_seat_packs", "UPDATE")},
    "CANCEL_PENDING": {("class_enrollments", "UPDATE"), ("memberships", "UPDATE")},
    "B5": {("profiles", "INSERT"), ("memberships", "INSERT")},
}
# (rango, subespacio) de la clave de cada recurso de SPEC: la tabla del recurso decide el subespacio (R6: invitacion 1, codigo 2).
RES_NS = {"org": (1, 1), "profile": (2, 1), "member": (3, 1), "teacher": (3, 1), "new_teacher": (3, 1), "student": (3, 1),
          "m1_members": (3, 1), "slot": SLOT_NS, "klass": (4, 1), "classes_of_member": (4, 1), "assignment": (5, 1),
          "invitation": (6, 1), "invitations_of_member": (6, 1), "code": (6, 2), "enrollment": (7, 1),
          "enrollments_of_member": (7, 1), "conversation": (8, 1), "conversation_of": (8, 1), "turn": (9, 1),
          "pair_enrollment": (7, 1), "m1_pair_enrollments": (7, 1), "profile_of_student": (2, 1),
          "cap": (4, 2), "c6_cap": (4, 2), "pack_cap": (4, 2), "enr_student": (3, 1), "enr_class": (4, 1), "enr_profile": (2, 1), "new_member": (3, 1),
          "org_of_student": (1, 1), "c6_org": (1, 1), "c6_profile": (2, 1), "c6_slot": SLOT_NS, "c6_members": (3, 1),
          "c6_klass": (4, 1), "c6_pair": (7, 1)}


def _ids(c, sql, *a):
    return [r[0] for r in c.execute(sql, a).fetchall()]


def _c6_ctx(c, p):
    """(clase, organizacion, perfil) de una llamada a C6, derivados como en C6.body (sin bloqueo; columnas inmutables)."""
    r = c.execute("SELECT d.class_id, k.organization_id FROM class_join_codes d JOIN classes k ON k.id = d.class_id WHERE d.id=%s",
                  (p["code"],)).fetchone()
    prof = p.get("profile")
    if prof is None and p.get("student") is not None:
        u = c.execute("SELECT user_id FROM memberships WHERE id=%s", (p["student"],)).fetchone()
        prof = u[0] if u else None
    return (r[0], r[1], prof) if r else (None, None, prof)


def _c6_members(c, p):
    K, org, prof = _c6_ctx(c, p)
    return sorted({str(p["new_id"])} | {str(u) for u in _ids(
        c, "SELECT id FROM memberships WHERE organization_id=%s AND user_id=%s AND role='student' AND anonymized_at IS NULL", org, prof)})


RESOLVE = {
    "cap": lambda c, p: [p["klass"]], "c6_cap": lambda c, p: [_c6_ctx(c, p)[0]],
    "pack_cap": lambda c, p: _ids(c, "SELECT class_id FROM class_seat_packs WHERE id=%s", p["pack"]),
    "enr_student": lambda c, p: _ids(c, "SELECT student_membership_id FROM class_enrollments WHERE id=%s", p["enrollment"]),
    "enr_class": lambda c, p: _ids(c, "SELECT class_id FROM class_enrollments WHERE id=%s", p["enrollment"]),
    "enr_profile": lambda c, p: _ids(c, "SELECT m.user_id FROM class_enrollments e JOIN memberships m ON m.id = e.student_membership_id "
                                        "WHERE e.id=%s AND m.user_id IS NOT NULL", p["enrollment"]),
    "new_member": lambda c, p: [p["new_id"]],
    "c6_org": lambda c, p: [_c6_ctx(c, p)[1]], "c6_klass": lambda c, p: [_c6_ctx(c, p)[0]],
    "c6_profile": lambda c, p: [_c6_ctx(c, p)[2]],
    "c6_slot": lambda c, p: [("slot", _c6_ctx(c, p)[1], _c6_ctx(c, p)[2], "student")],
    "c6_members": _c6_members,
    "c6_pair": lambda c, p: _ids(c, "SELECT id FROM class_enrollments WHERE class_id=%s AND student_membership_id::text = ANY(%s)",
                                 _c6_ctx(c, p)[0], _c6_members(c, p)),
    "org": lambda c, p: [p["org"]], "member": lambda c, p: [p["member"]], "teacher": lambda c, p: [p["teacher"]],
    "new_teacher": lambda c, p: [p["new_teacher"]], "student": lambda c, p: [p["student"]], "klass": lambda c, p: [p["klass"]],
    "code": lambda c, p: [p["code"]], "enrollment": lambda c, p: [p["enrollment"]], "invitation": lambda c, p: [p["invitation"]],
    "profile": lambda c, p: [p["profile"]], "assignment": lambda c, p: [p["assignment"]],
    "conversation": lambda c, p: [p["conversation"]], "turn": lambda c, p: [p["turn"]],
    "classes_of_member": lambda c, p: _ids(c, "SELECT DISTINCT class_id FROM class_enrollments WHERE student_membership_id=%s AND status <> 'removed'", p["member"]),
    "enrollments_of_member": lambda c, p: _ids(c, "SELECT id FROM class_enrollments WHERE student_membership_id=%s AND status <> 'removed'", p["member"]),
    "invitations_of_member": lambda c, p: _ids(c, "SELECT id FROM invitations WHERE membership_id=%s", p["member"]),
    "conversation_of": lambda c, p: _ids(c, "SELECT id FROM conversations WHERE assignment_id=%s AND student_membership_id=%s",
                                         p["assignment"], p["student"]),   # el fixture de F1 la crea antes (F1: ON CONFLICT DO NOTHING)
    "slot": lambda c, p: [("slot", p["org"], p["profile"], p.get("role", "student"))],
    "org_of_student": lambda c, p: _ids(c, "SELECT organization_id FROM memberships WHERE id=%s", p["student"]),
    "profile_of_student": lambda c, p: [u for u in _ids(c, "SELECT user_id FROM memberships WHERE id=%s", p["student"]) if u is not None],
    "pair_enrollment": lambda c, p: _ids(c, "SELECT id FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s",
                                         p["klass"], p["student"]),
    "m1_pair_enrollments": lambda c, p: _ids(c, "SELECT e.id FROM class_enrollments e JOIN memberships m ON m.id = e.student_membership_id "
                                             "WHERE e.class_id=%s AND m.organization_id=%s AND m.user_id=%s AND m.anonymized_at IS NULL",
                                             p["klass"], p["org"], p["profile"]),
    "m1_members": lambda c, p: sorted({str(p["new_id"])} | {str(u) for u in _ids(
        c, "SELECT id FROM memberships WHERE organization_id=%s AND user_id=%s AND role=%s AND anonymized_at IS NULL", p["org"],
        p["profile"], p.get("role", "student"))}),   # R-1
}


def _fixture(c, opname):
    """Estado en el que la operacion llega a escribir (camino OK / ANONYMIZED). Devuelve params."""
    x = F.base(c)
    if opname == "E8a_student":
        c.execute("UPDATE classes SET status='archived' WHERE id=%s", (x.K3,))
        F.add_enrollment(c, x, x.S1, x.K2, "active"); F.add_enrollment(c, x, x.S1, x.K3, "active")   # residuales (K-7)
        F.add_invitation(c, x, x.K1, x.S1)
        return dict(member=x.S1)
    if opname == "E8a_teacher":
        F.add_invitation(c, x, x.K2, x.PM)
        return dict(member=x.PM)                                         # PM solo tiene K2 archivada
    if opname == "C1": return dict(org=x.org, teacher=x.P1)
    if opname == "C3": return dict(teacher=x.PM, klass=x.K2)
    if opname == "C4": return dict(new_teacher=x.PM, klass=x.K1)
    if opname == "C6": F.add_code(c, x); return dict(org=x.org, profile=x.prof_S1, student=x.S1, klass=x.K1, code=x.code, new_id=F.U())
    if opname == "C7": return dict(student=x.S1, klass=x.K1)
    if opname == "C8": return dict(student=x.S1, klass=x.K1, enrollment=F.add_enrollment(c, x, x.S1, x.K1, "pending"))
    if opname == "B3": F.add_invitation(c, x); return dict(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv)
    if opname == "B7":
        F.add_invitation(c, x)
        F.make_pending_activation(c, x)
        return dict(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv)
    if opname == "F1":
        F.add_conversation(c, x, x.S1)
        return dict(org=x.org, student=x.S1, klass=x.K1, assignment=x.T1, enrollment=F.add_enrollment(c, x, x.S1, x.K1, "active"))
    if opname == "ARCHIVE": return dict(teacher=x.P1, klass=x.K1)
    if opname == "UNENROLL": return dict(student=x.S1, klass=x.K1, enrollment=F.add_enrollment(c, x, x.S1, x.K1, "active"))
    if opname == "TURN_END":
        cv = F.add_conversation(c, x, x.S1); return dict(conversation=cv, turn=F.add_turn(c, cv, "reserved"))
    if opname == "F7": return dict(student=x.S1, klass=x.K1)
    if opname == "REVOKE_INV": F.add_invitation(c, x); return dict(invitation=x.inv)
    if opname == "REVOKE_CODE": F.add_code(c, x); return dict(code=x.code)
    if opname == "ORG_UPDATE": return dict(org=x.org, status="suspended")
    if opname == "ADD_SEATS": return dict(klass=x.K1, seats=5)
    if opname == "CANCEL_SEATS":
        pk = F.U(); c.execute("INSERT INTO class_seat_packs (id, class_id, seats, status) VALUES (%s,%s,5,'active')", (pk, x.K1))
        return dict(pack=pk)
    if opname == "CANCEL_PENDING": return dict(enrollment=F.add_enrollment(c, x, x.S1, x.K1, "pending"))
    if opname == "B5": return dict(org=x.org, profile=F.U(), new_id=F.U())
    if opname in ("M1", "M1_class"):       # usuario nuevo sin membresia en la organizacion: ruta CREATED
        prof = F.U(); c.execute("INSERT INTO profiles VALUES (%s,'active')", (prof,))
        p = dict(org=x.org, profile=prof, new_id=F.U())
        if opname == "M1_class": p["klass"] = x.K1
        return p
    # v0.3.7: rutas de reactivacion: la inscripcion (S1, K1) existe y esta retirada
    if opname.endswith("_re"):
        e = F.add_enrollment(c, x, x.S1, x.K1, "removed")
        c.execute("UPDATE class_enrollments SET removed_at=now(), removal_reason='manual' WHERE id=%s", (e,))
        if opname == "C6_re": F.add_code(c, x); return dict(org=x.org, profile=x.prof_S1, student=x.S1, klass=x.K1, code=x.code, new_id=F.U())
        if opname == "C7_re": return dict(student=x.S1, klass=x.K1)
        if opname == "B3_re": F.add_invitation(c, x); return dict(org=x.org, student=x.S1, klass=x.K1, invitation=x.inv)
        if opname == "B7_re":
            F.add_invitation(c, x)
            F.make_pending_activation(c, x)
            return dict(profile=x.prof_S1, student=x.S1, klass=x.K1, invitation=x.inv)
        if opname == "M1_class_re": return dict(org=x.org, profile=x.prof_S1, new_id=F.U(), klass=x.K1)
    raise ValueError(opname)


def _held(fx, pid):
    """Bloqueos de aviso concedidos a `pid`: {clave_64: modo}. Clave int8 en pg_locks: classid = 32 bits altos, objid = bajos,
    objsubid = 1. Cualquier bloqueo con la forma int4x2 (objsubid = 2) se devuelve como ('int4x2', classid, objid): no deberia haber."""
    out = {}
    for hi, lo, sub, mode in fx.execute("SELECT classid::bigint, objid::bigint, objsubid, mode FROM pg_locks WHERE pid=%s "
                                        "AND locktype='advisory' AND granted", (pid,)).fetchall():
        k = (hi << 32) | lo if sub == 1 else ("int4x2", hi, lo)
        prev = out.get(k)
        out[k] = "ExclusiveLock" if "ExclusiveLock" in (mode, prev) else mode
    return out


def key_of(fx, res, u):
    """Clave de 64 bits de un recurso de SPEC calculada en el SERVIDOR (pocg_akey / pocg_akey_slot)."""
    if isinstance(u, tuple) and u[0] == "slot":
        return fx.execute("SELECT pocg_akey_slot(%s::uuid, %s::uuid, %s)", (u[1], u[2], u[3] if len(u) > 3 else "student")).fetchone()[0]
    r, sub = RES_NS[res]
    return fx.execute("SELECT pocg_akey(%s, %s, %s::uuid)", (r, sub, u)).fetchone()[0]


def decode(k):
    """(rango, sub, hash56) de una clave de 64 bits."""
    return (k >> 59) & 0xF, (k >> 56) & 0x7, k & ((1 << 56) - 1)


def audit_once(rig, opname, skip=()):
    """Ejecuta la operacion y devuelve el registro de auditoria."""
    rec = dict(kind="coverage", scenario=f"COV-audit {opname}", order=("omitido:" + ",".join(skip)) if skip else "completo",
               status=PASS, failures=[], inconclusive=[], sqlstates=[])
    with rig.fx.transaction():
        p = _fixture(rig.fx, opname)
    spec = SPEC[opname]
    pre = {res: RESOLVE[res](rig.fx, p) for _, _, res in spec}
    op = OP_CLASS[opname](skip=skip, label_steps=False, **p)
    h = rig.s1.submit(op.run_hold).result(config.OP_TIMEOUT)
    held = _held(rig.fx, rig.s1.pid) if h["state"] == "held" else {}
    out = rig.s1.submit(op.run_rest).result(config.OP_TIMEOUT)
    after = _held(rig.fx, rig.s1.pid)
    resolved = pre
    missing, empty = [], []
    for rank, mode, res in spec:
        ids = resolved.get(res) or []
        if not ids: empty.append(f"{rank}:{res}")
        for u in ids:
            got = held.get(key_of(rig.fx, res, u))
            ok = got == "ExclusiveLock" or (mode == "C" and got == "ShareLock")
            if not ok:
                missing.append(f"{rank} {mode} {res}={u} (tenia {got})")
    rec.update(op=opname, hold_state=h["state"], result=out["result"], sqlstate=out["sqlstate"], error=out["error"],
               held=sorted(f"R{decode(k)[0]}.{decode(k)[1]}:{k}:{m}" if isinstance(k, int) else f"{k}:{m}" for k, m in held.items()),
               missing=missing, held_after_end=len(after))
    if empty:
        rec["inconclusive"].append(f"fixture sin recursos para {empty} (la auditoria no puede comprobarlos)")
    if after:
        rec["failures"].append(f"tx:quedaron {len(after)} bloqueos de aviso tras COMMIT/ROLLBACK")
    if not skip:
        if missing: rec["failures"].append("coverage:faltan bloqueos de SPEC: " + "; ".join(missing))
        want = EXPECTED_RESULT.get(opname, "OK")
        if out["result"] != want or out["sqlstate"]:
            rec["failures"].append(f"coverage:resultado {out['result']}/{out['sqlstate']} (esperado {want}; error={out['error']})")
    else:
        r = skip[0]
        audit_det = any(m.startswith(r + " ") for m in missing)
        guard_det = out["sqlstate"] == "PX001"
        rec.update(audit_detected=audit_det, guard_detected=guard_det, guard_expected=(opname, r) in GUARD_EXPECTED)
        if not audit_det:
            rec["failures"].append(f"coverage:la auditoria NO detecto la omision de {r}")
        if (opname, r) in GUARD_EXPECTED and not guard_det:
            rec["failures"].append(f"coverage:la guardia NO bloqueo la escritura sin {r} (resultado {out['result']}/{out['sqlstate']})")
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    return rec


def static_checks():
    """Exhaustividad de SPEC frente a las subclases de Op y ausencia de bloqueos de aviso de SESION en las fuentes."""
    rec = dict(kind="coverage", scenario="COV-static", order="-", status=PASS, failures=[], inconclusive=[], sqlstates=[])
    names = {cls.name for cls in vars(OPS).values() if isinstance(cls, type) and issubclass(cls, Op) and cls is not Op}
    covered = {OP_CLASS[k].name for k in SPEC}
    rec["op_classes"] = sorted(names); rec["spec_ops"] = sorted(SPEC)
    if names - covered:
        rec["failures"].append(f"coverage:operaciones sin entrada en SPEC: {sorted(names - covered)}")
    pat = re.compile(r"pg_(try_)?advisory_(un)?lock(_shared)?\s*\(")
    hits = []
    for d in ("pocg", "sql", "scripts"):
        for dp, _, fs in os.walk(os.path.join(ROOT, d)):
            for fn in fs:
                if not fn.endswith((".py", ".sql", ".sh")) or fn == "coverage.py": continue
                for i, line in enumerate(open(os.path.join(dp, fn), encoding="utf-8"), 1):
                    if pat.search(line): hits.append(f"{os.path.relpath(os.path.join(dp, fn), ROOT)}:{i}")
    rec["session_level_calls"] = hits
    if hits:
        rec["failures"].append(f"coverage:bloqueos de aviso de SESION en {hits} (solo se permiten los _xact_)")
    # v0.3.6: ninguna funcion plpgsql que tome bloqueos de aviso tiene bloque EXCEPTION (TX-5: se liberarian al capturar un error);
    # ninguna operacion usa SAVEPOINT ni transacciones anidadas.
    exc = []
    for fn in sorted(os.listdir(os.path.join(ROOT, "sql"))):
        if not fn.endswith(".sql"): continue
        txt = open(os.path.join(ROOT, "sql", fn), encoding="utf-8").read()
        for m in re.finditer(r"CREATE FUNCTION (\w+)\(.*?\$\$(.*?)\$\$", txt, re.S):
            body = m.group(2)
            if re.search(r"advisory|pocg_alock", body) and re.search(r"\bEXCEPTION\b", body):
                exc.append(f"{fn}:{m.group(1)}")
    ops_src = open(os.path.join(ROOT, "pocg", "ops.py"), encoding="utf-8").read()
    sp = [w for w in ("SAVEPOINT", ".transaction(") if w in ops_src]
    rec["lock_functions_with_exception_block"] = exc; rec["ops_subtransactions"] = sp
    if exc: rec["failures"].append(f"coverage:funciones que toman bloqueos dentro de un bloque EXCEPTION: {exc}")
    if sp: rec["failures"].append(f"coverage:operaciones con subtransacciones: {sp}")
    # v0.3.7: orden global. Cada ruta de la matriz adquiere los rangos en orden NO decreciente de (rango, subespacio)
    # (R3S = R3 sub 0 va antes de R3 sub 1). Con las claves de cada llamada ordenadas (pocg_alock), ninguna pareja de transacciones
    # puede esperarse en ciclo por bloqueos de aviso. Las comparaciones de mismo rango usan la misma llamada o el mismo recurso.
    order_key = lambda r: {"R3S": (3, 0), "R4K": (4, 2)}[r] if r in ("R3S", "R4K") else (int(r[1:]), 1)   # 4c: R4K = R4 sub 2
    bad_order = [f"{k}: {[r for r, _, _ in v]}" for k, v in SPEC.items()
                 if any(order_key(a) > order_key(b) for (a, _, _), (b, _, _) in zip(v, v[1:]))]
    rec["global_order_violations"] = bad_order
    if bad_order: rec["failures"].append(f"coverage:rutas que no respetan el orden global R1-R9: {bad_order}")
    xact_used = OPS.MECH == "advisory"
    rec["note"] = "coverage.py usa bloqueos de sesion SOLO en TX-9 (contraste deliberado)"
    rec["status"] = FAIL if rec["failures"] else PASS
    return rec


# ------------------------------------------------------------------ 3. naturaleza transaccional
def _try(c, k):
    """Intenta el bloqueo exclusivo (clave int8) en una transaccion corta; True si se concede (y lo suelta al terminar)."""
    c.execute("BEGIN"); r = c.execute("SELECT pg_try_advisory_xact_lock(%s::bigint)", (k,)).fetchone()[0]; c.execute("ROLLBACK")
    return r


def _lockx(c, k):
    c.execute("SELECT pocg_alock(ARRAY[%s]::bigint[], false)", (k,))


def mk(rank, sub, h):
    return (((rank << 3) | sub) << 56) | h


def tx_tests(rig):
    out = []
    K = mk(3, 1, 123456789)

    def case(name, fn):
        rec = dict(kind="coverage", scenario=name, order="-", status=PASS, failures=[], inconclusive=[], sqlstates=[])
        try:
            fn(rec)
        except Exception as e:
            rec["inconclusive"].append(f"{type(e).__name__}: {e}"); rec["traceback"] = traceback.format_exc()[-800:]
        finally:
            try: rig.reset()
            except Exception: rig.recover()
        rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
        out.append(rec)

    def chk(rec, cond, msg):
        if not cond: rec["failures"].append("tx:" + msg)

    def tx1(rec):   # COMMIT
        rig.s1.submit(lambda c: (c.execute("BEGIN"), _lockx(c, K))).result(30)
        held = rig.s2.submit(_try, K).result(30)
        rig.s1.submit(lambda c: c.execute("COMMIT")).result(30)
        free = rig.s2.submit(_try, K).result(30)
        rec.update(held_during=not held, free_after=free, left=len(_held(rig.fx, rig.s1.pid)))
        chk(rec, not held, "el bloqueo no excluia antes del COMMIT"); chk(rec, free and rec["left"] == 0, "sigue tomado tras COMMIT")
    case("TX-1 liberacion tras COMMIT", tx1)

    def tx2(rec):   # ROLLBACK
        rig.s1.submit(lambda c: (c.execute("BEGIN"), _lockx(c, K))).result(30)
        held = rig.s2.submit(_try, K).result(30)
        rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
        free = rig.s2.submit(_try, K).result(30)
        rec.update(held_during=not held, free_after=free)
        chk(rec, not held, "no excluia"); chk(rec, free, "sigue tomado tras ROLLBACK")
    case("TX-2 liberacion tras ROLLBACK", tx2)

    def tx3(rec):   # error SQL: la transaccion abortada conserva el bloqueo hasta ROLLBACK
        def f(c):
            c.execute("BEGIN"); _lockx(c, K)
            try: c.execute("SELECT 1/0")
            except psycopg.Error as e: return e.sqlstate
        st = rig.s1.submit(f).result(30)
        held_aborted = not rig.s2.submit(_try, K).result(30)
        rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
        free = rig.s2.submit(_try, K).result(30)
        rec.update(error_sqlstate=st, held_while_aborted=held_aborted, free_after_rollback=free)
        chk(rec, st == "22012", f"error inesperado {st}"); chk(rec, free, "sigue tomado tras ROLLBACK del error")
    case("TX-3 error dentro de la transaccion", tx3)

    def tx4(rec):   # excepcion real de una operacion (guardia PX001 en E8a sin R3): el arnes hace ROLLBACK y no queda nada
        with rig.fx.transaction():
            p = _fixture(rig.fx, "E8a_student")
        op = E8a(skip=("R3",), label_steps=False, **p)
        out = rig.s1.submit(op.run_all).result(config.OP_TIMEOUT)
        left = _held(rig.fx, rig.s1.pid)
        rec.update(sqlstate=out["sqlstate"], left=len(left))
        chk(rec, out["sqlstate"] == "PX001", f"se esperaba PX001, se obtuvo {out['sqlstate']}")
        chk(rec, not left, f"quedaron {len(left)} bloqueos tras la excepcion")
    case("TX-4 excepcion de una operacion", tx4)

    def tx5(rec):   # subtransacciones: ROLLBACK TO SAVEPOINT y bloque EXCEPTION de plpgsql
        def f(c):
            c.execute("BEGIN"); c.execute("SAVEPOINT a"); _lockx(c, K); c.execute("ROLLBACK TO SAVEPOINT a")
        rig.s1.submit(f).result(30)
        free_sp = rig.s2.submit(_try, K).result(30)
        rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
        def g(c):
            c.execute("BEGIN")
            c.execute(f"DO $$ BEGIN BEGIN PERFORM pocg_alock(ARRAY[{int(K)}::bigint], false); PERFORM 1/0; "
                      "EXCEPTION WHEN division_by_zero THEN NULL; END; END $$")
        rig.s1.submit(g).result(30)
        free_exc = rig.s2.submit(_try, K).result(30)
        rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
        def h(c):   # bloqueo tomado en subtransaccion que se CONFIRMA (RELEASE): pasa a la transaccion padre
            c.execute("BEGIN"); c.execute("SAVEPOINT a"); _lockx(c, K); c.execute("RELEASE SAVEPOINT a")
        rig.s1.submit(h).result(30)
        held_rel = not rig.s2.submit(_try, K).result(30)
        rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
        rec.update(released_by_rollback_to_savepoint=free_sp, released_by_plpgsql_exception=free_exc, kept_after_release_savepoint=held_rel)
        # comportamiento observado que se DOCUMENTA (implicacion: tomar los bloqueos fuera de bloques EXCEPTION)
        chk(rec, held_rel, "un bloqueo de una subtransaccion confirmada no paso a la transaccion padre")
        rec["implication"] = ("un bloqueo tomado dentro de una subtransaccion que se deshace (SAVEPOINT/EXCEPTION) "
                              + ("SE LIBERA" if (free_sp and free_exc) else "NO se libera")
                              + ": las funciones reales deben tomar los bloqueos fuera de bloques EXCEPTION")
    case("TX-5 subtransacciones", tx5)

    def tx6(rec):   # cancelacion mientras espera
        s0 = db.Session(rig.schema, "T0", 30000, guard=False)
        try:
            s0.submit(lambda c: (c.execute("BEGIN"), _lockx(c, K))).result(30)
            K2 = K + 1
            def waiter(c):
                c.execute("BEGIN"); _lockx(c, K2)
                try: _lockx(c, K); return "concedido"
                except psycopg.Error as e: return e.sqlstate
            f = rig.s1.submit(waiter)
            obs = rig.obs.wait_blocked(rig.s1.pid, s0.pid, f, None, config.T_MAX_HARNESS)
            rig.obs.conn.execute("SELECT pg_cancel_backend(%s)", (rig.s1.pid,))
            st = f.result(30)
            k2_held = not rig.s2.submit(_try, K2).result(30)
            rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
            k2_free = rig.s2.submit(_try, K2).result(30)
            waiting_left = rig.fx.execute("SELECT count(*) FROM pg_locks WHERE pid=%s AND NOT granted", (rig.s1.pid,)).fetchone()[0]
            s0.submit(lambda c: c.execute("COMMIT")).result(30)
            k_free = rig.s2.submit(_try, K).result(30)
            rec.update(observed=obs["status"], sqlstate=st, k2_held_after_cancel=k2_held, k2_free_after_rollback=k2_free,
                       waiting_entries_left=waiting_left, k_free_after_holder_commit=k_free)
            chk(rec, obs["status"] == "blocked", "no se observo la espera"); chk(rec, st == "57014", f"cancelacion dio {st}")
            chk(rec, k2_free and k_free and waiting_left == 0, "quedaron bloqueos o esperas tras cancelar y deshacer")
        finally:
            s0.close()
    case("TX-6 cancelacion en espera", tx6)

    def tx7(rec):   # cancelacion mientras ejecuta con el bloqueo tomado
        f = rig.s1.submit(lambda c: (c.execute("BEGIN"), _lockx(c, K), _sleep(c))[2])
        t0 = time.monotonic(); seen_sleep = False
        while time.monotonic() - t0 < 5:
            # v0.3.8 etapa 2: lo lee el observador (pg_monitor). Con el rol de fixtures, state y query de otro rol son
            # '<insufficient privilege>' y el bucle esperaba 5 s a ciegas (hallazgo de la comparacion con la linea base).
            r = rig.obs.conn.execute("SELECT state, left(query, 40) FROM pg_stat_activity WHERE pid=%s", (rig.s1.pid,)).fetchone()
            if r and r[0] == "active" and "pg_sleep" in (r[1] or ""): seen_sleep = True; break
            time.sleep(0.005)
        rig.obs.conn.execute("SELECT pg_cancel_backend(%s)", (rig.s1.pid,))
        st = f.result(30)
        held = not rig.s2.submit(_try, K).result(30)
        rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
        free = rig.s2.submit(_try, K).result(30)
        rec.update(sqlstate=st, held_until_rollback=held, free_after_rollback=free, observed_sleep_before_cancel=seen_sleep)
        chk(rec, seen_sleep, "no se observo la sesion ejecutando pg_sleep antes de cancelar")
        chk(rec, st == "57014", f"cancelacion dio {st}"); chk(rec, free, "sigue tomado tras ROLLBACK")
    case("TX-7 cancelacion en ejecucion", tx7)

    def tx8(rec):   # terminacion de la conexion
        rig.s1.submit(lambda c: (c.execute("BEGIN"), _lockx(c, K))).result(30)
        pid = rig.s1.pid
        rig.obs.conn.execute("SELECT pg_terminate_backend(%s)", (pid,))
        t0 = time.monotonic(); free = False
        while time.monotonic() - t0 < 10 and not free:
            free = rig.s2.submit(_try, K).result(30)
            if not free: time.sleep(0.01)
        rec.update(free_after_terminate=free, seconds=time.monotonic() - t0)
        chk(rec, free, "el bloqueo sobrevivio a la terminacion de la sesion")
        rig.recover()
    case("TX-8 terminacion de la sesion", tx8)

    def tx9(rec):   # contraste: un bloqueo de SESION sobrevive al COMMIT (por eso el protocolo solo usa _xact_)
        def f(c):
            c.execute("SELECT pg_advisory_lock(%s::bigint)", (K,))   # deliberado: contraste
            c.execute("BEGIN"); c.execute("COMMIT")
        rig.s1.submit(f).result(30)
        held = not rig.s2.submit(_try, K).result(30)
        rig.s1.submit(lambda c: c.execute("SELECT pg_advisory_unlock(%s::bigint)", (K,))).result(30)
        rec.update(session_lock_survives_commit=held)
        chk(rec, held, "comportamiento inesperado del bloqueo de sesion")
    case("TX-9 contraste: bloqueo de sesion", tx9)
    return out


def _sleep(c):
    try:
        c.execute("SELECT pg_sleep(30)"); return "sin_cancelar"
    except psycopg.Error as e:
        return e.sqlstate


# ------------------------------------------------------------------ 4. colisiones
# v0.3.6: con 56 bits de hash no se pueden encontrar colisiones reales (~2^28 uuids por par y memoria proporcional).
# Las pruebas de colision se ejecutan en un ESQUEMA AUXILIAR identico (schema.sql + guardia) en el que SOLO pocg_h56 se
# sustituye por su version truncada a COL_BITS bits; pocg_akey, pocg_alock, la guardia y las operaciones son las mismas.
# Lo que se prueba (deduplicar, ordenar por clave, que una colision solo ANADA contencion) no depende del ancho del hash.
COL_BITS = 20


def h56_py(text, bits=56):
    return int(hashlib.md5(text.encode()).hexdigest()[:14], 16) & ((1 << bits) - 1)


def akey_py(rank, sub, u, bits=56):
    return mk(rank, sub, h56_py(str(u), bits))


def akey_slot_py(org, usr, role="student", bits=56):
    return mk(3, 0, h56_py(f"{org}/{usr}/{role}", bits))


def col_schema_setup(run_):
    """Crea <esquema>_col: mismo esquema y guardia; pocg_h56 truncada a COL_BITS bits. Devuelve su nombre."""
    aux = run_.schema + "_col"
    from . import install
    with pgconn.connect(config.ADMIN_DSN, autocommit=True) as a:
        a.execute(f"DROP SCHEMA IF EXISTS {aux} CASCADE")
    install.install_schema(aux, with_guard=True)   # v0.3.8: roles, X1 y T-V13
    with db.connect(aux, "col-setup", role="owner") as c:
        c.execute(f"CREATE OR REPLACE FUNCTION pocg_h56(t text) RETURNS bigint LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE "
                  f"AS $$ SELECT ('x' || substr(md5(t), 1, 14))::bit(56)::bigint & {(1 << COL_BITS) - 1} $$")
    return aux


def col_schema_drop(aux):
    with pgconn.connect(config.ADMIN_DSN, autocommit=True) as a:
        a.execute(f"DROP SCHEMA IF EXISTS {aux} CASCADE")


class CollisionPool:
    """Pares de uuid v4 DISTINTOS con el mismo hash truncado a COL_BITS bits (misma clave en el esquema de colisiones),
    por busqueda determinista (semilla). Cada par se usa una sola vez (ids nuevos por iteracion, C.4)."""

    def __init__(self, seed, need, bits=COL_BITS):
        rng = random.Random(f"{seed}:collisions:{bits}")
        self.bits = bits
        buckets = {}
        self.pairs = []
        n = 0
        while len(self.pairs) < need:
            u = uuid.UUID(int=rng.getrandbits(128), version=4)
            n += 1
            h = h56_py(str(u), bits)
            other = buckets.pop(h, None)
            if other is None:
                buckets[h] = u
            else:
                self.pairs.append((other, u))
        self.generated = n
        self.i = 0
        self.lock = threading.Lock()

    def take(self):
        with self.lock:
            p = self.pairs[self.i]; self.i += 1
            return p


def col_scenarios(pool):
    """CON-39-col: K3 colisiona con K2 y S1 esta inscrito en las dos (archivadas): el paso R4 de E8a toma UNA clave para dos
    clases; C3 sobre K2 debe seguir excluido. CON-37a-col: S2 colisiona con S1; C7(S2) no comparte recurso con E8a(S1)
    pero comparte clave: contencion FALSA esperada (bloqueo en R3), resultados independientes del orden."""
    def s39col(c):
        k2, k3 = pool.take()
        x = F.base(c, ids={"K2": k2, "K3": k3})
        c.execute("UPDATE classes SET status='archived' WHERE id=%s", (x.K3,))
        x.E = F.add_enrollment(c, x, x.S1, x.K2, "active")
        x.E3 = F.add_enrollment(c, x, x.S1, x.K3, "active")
        return x

    def s37col(c):
        s1, s2 = pool.take()
        x = F.base(c, ids={"S1": s1, "S2": s2})
        return x

    def p37col(c, x, order, o1, o2):
        n = c.execute("SELECT count(*) FROM class_enrollments WHERE student_membership_id=%s AND class_id=%s", (x.S2, x.K1)).fetchone()[0]
        a = c.execute("SELECT anonymized_at IS NOT NULL FROM memberships WHERE id=%s", (x.S1,)).fetchone()[0]
        return [] if (n, a) == (1, True) else [f"post: (inscripcion S2/K1, S1 anonimizado)=({n},{a}), esperado (1, True)"]

    return [
        Scn("CON-39-col", s39col, lambda x: C3(teacher=x.PM, klass=x.K2), lambda x: x.S1,
            {"A": ("DEFERRED(active_enrollment)", "OK"), "B": ("ANONYMIZED", "OK")},
            {"A": ("T1", "R4"), "B": ("T2", "R4")}, p39),
        Scn("CON-37a-col", s37col, lambda x: C7(student=x.S2, klass=x.K1), lambda x: x.S1,
            {"A": ("ANONYMIZED", "OK"), "B": ("ANONYMIZED", "OK")},
            {"A": ("T1", "R3"), "B": ("T2", "R3")}, p37col),
    ]


def col_static(rig_main, rig, pool):
    """COL-0: la clave de Python coincide con pocg_akey en el servidor (esquema principal, 56 bits; y esquema de colisiones,
    COL_BITS bits) y los pares colisionan en el servidor; COL-2: misma parte de hash en rangos/subespacios distintos no se
    bloquea (el rango y el subespacio forman parte de la clave)."""
    out = []
    rec = dict(kind="coverage", scenario="COL-0 claves", order="-", status=PASS, failures=[], inconclusive=[], sqlstates=[])
    sample = [p for pr in pool.pairs[:50] for p in pr] + [uuid.uuid4() for _ in range(200)]
    bad = []
    for rg, bits in ((rig_main, 56), (rig, pool.bits)):
        for r_, s_ in ((3, 1), (4, 1), (6, 1), (6, 2)):
            srv = dict(rg.fx.execute("SELECT u::text, pocg_akey(%s, %s, u) FROM unnest(%s::uuid[]) u", (r_, s_, sample)).fetchall())
            bad += [f"{bits}b R{r_}.{s_} {u}" for u in sample if srv[str(u)] != akey_py(r_, s_, u, bits)]
        org, usr = uuid.uuid4(), uuid.uuid4()
        if rg.fx.execute("SELECT pocg_akey_slot(%s::uuid, %s::uuid, 'student')", (org, usr)).fetchone()[0] != akey_slot_py(org, usr, "student", bits):
            bad.append(f"{bits}b ranura")
    same = all(rig.fx.execute("SELECT pocg_akey(3,1,%s::uuid) = pocg_akey(3,1,%s::uuid)", (a_, b_)).fetchone()[0] for a_, b_ in pool.pairs[:50])
    distinct_main = all(not rig_main.fx.execute("SELECT pocg_akey(3,1,%s::uuid) = pocg_akey(3,1,%s::uuid)", (a_, b_)).fetchone()[0]
                        for a_, b_ in pool.pairs[:50])
    rec.update(checked=len(sample), mismatches=bad[:5], pairs_collide_in_collision_schema=same,
               pairs_distinct_with_56_bits=distinct_main, uuids_generated=pool.generated, pairs_found=len(pool.pairs), bits=pool.bits)
    if bad or not same: rec["failures"].append("collision:la clave de Python no coincide con pocg_akey o los pares no colisionan")
    rec["status"] = FAIL if rec["failures"] else PASS
    out.append(rec)
    rec = dict(kind="coverage", scenario="COL-2 espacios de nombres", order="-", status=PASS, failures=[], inconclusive=[], sqlstates=[])
    h = 777
    rig.s1.submit(lambda c: (c.execute("BEGIN"), _lockx(c, mk(3, 1, h)))).result(30)
    other_rank = rig.s2.submit(_try, mk(4, 1, h)).result(30)
    other_sub = rig.s2.submit(_try, mk(3, 0, h)).result(30)
    same_ns = rig.s2.submit(_try, mk(3, 1, h)).result(30)
    rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
    rig.s1.submit(lambda c: (c.execute("BEGIN"), _lockx(c, mk(6, 1, h)))).result(30)
    r6_other_table = rig.s2.submit(_try, mk(6, 2, h)).result(30)
    rig.s1.submit(lambda c: c.execute("ROLLBACK")).result(30)
    rec.update(other_rank_free=other_rank, other_sub_free=other_sub, r6_invitation_vs_code_free=r6_other_table,
               same_namespace_blocked=not same_ns)
    if not (other_rank and other_sub and r6_other_table) or same_ns:
        rec["failures"].append("collision:los espacios de nombres no aislan como se espera")
    rec["status"] = FAIL if rec["failures"] else PASS
    out.append(rec)
    return out


def col_deadlock(rig, pool, reps, seed):
    """COL-4: dos transacciones toman en UN paso conjuntos con ids en orden inverso y una colision dentro del conjunto
    ({c, a} frente a {b, c}, a y b con la misma clave). Con pocg_alock (orden por clave) no debe haber 40P01."""
    rec = dict(kind="coverage", scenario="COL-4 orden por clave", order="-", status=PASS, failures=[], inconclusive=[], sqlstates=[])
    a, b = pool.take(); cid = uuid.uuid4()
    ka, kb, kc = akey_py(4, 1, a, pool.bits), akey_py(4, 1, b, pool.bits), akey_py(4, 1, cid, pool.bits)
    rng = random.Random(f"{seed}:col4")
    n40 = 0; done = 0
    try:
        for i in range(reps):
            bar = threading.Barrier(2)
            def t(keys, d):
                def f(c):
                    c.execute("BEGIN"); bar.wait(10); time.sleep(d)
                    try:
                        c.execute("SELECT pocg_alock(%s::bigint[], false)", (keys,)); time.sleep(0.001); c.execute("COMMIT"); return None
                    except psycopg.Error as e:
                        c.execute("ROLLBACK"); return e.sqlstate
                return f
            f1 = rig.s1.submit(t([kc, ka], rng.uniform(0, 0.002))); f2 = rig.s2.submit(t([kb, kc], rng.uniform(0, 0.002)))
            r = [f1.result(30), f2.result(30)]
            n40 += r.count("40P01"); done += 1
            if any(x and x != "40P01" for x in r): rec["failures"].append(f"sqlstate inesperado {r}")
    except Exception as e:
        rec["inconclusive"].append(f"{type(e).__name__}: {e}")
    rec.update(reps=done, deadlocks=n40, keys=[ka, kb, kc], ids=[str(a), str(b), str(cid)])
    if n40: rec["failures"].append(f"deadlock:{n40} x 40P01 con orden por clave")
    rec["status"] = INCONCLUSIVE if rec["inconclusive"] else (FAIL if rec["failures"] else PASS)
    return rec


# ------------------------------------------------------------------ etapa
def run_stage(run_, prof, seed, writer):
    """Devuelve el resumen; si el mecanismo no es advisory, la etapa no aplica."""
    if OPS.MECH != "advisory":
        rec = dict(kind="coverage", scenario="COV", order="-", status="NOT_APPLICABLE",
                   note="la auditoria por pg_locks y la guardia solo aplican a bloqueos de aviso; rows/gate se cubren con mutaciones")
        writer.write(rec)
        return dict(applicable=False)
    rig = db.Rig(run_.schema)
    recs = []
    try:
        recs.append(static_checks())
        for opname in SPEC:
            for i in range(prof.cov_reps):
                recs.append(audit_once(rig, opname))
                for rank, _, _ in SPEC[opname]:
                    recs.append(audit_once(rig, opname, skip=(rank,)))
                rig.reset()
        recs += tx_tests(rig)
        need = 2 * prof.col_det_reps * 2 + 2 * prof.col_race_reps + 60
        t0 = time.monotonic(); pool = CollisionPool(seed, need)
        aux = col_schema_setup(run_); crig = db.Rig(aux)
        try:
            recs += col_static(rig, crig, pool)
            recs[-1]["pool_seconds"] = time.monotonic() - t0
            col = {}
            for scn in col_scenarios(pool):
                cells = {"A": [], "B": [], "race": []}
                for order in "AB":
                    for it in range(prof.col_det_reps):
                        r = det.run_det_iteration(crig, scn, order, it); r["kind"] = "coverage-col"; writer.write(r); cells[order].append(r["status"])
                for it in range(prof.col_race_reps):
                    r = det.run_race_iteration(crig, scn, it, seed); r["kind"] = "coverage-col"; writer.write(r); cells["race"].append(r["status"])
                col[scn.id] = {k: {s: v.count(s) for s in (PASS, FAIL, INCONCLUSIVE)} for k, v in cells.items()}
            recs.append(col_deadlock(crig, pool, prof.col_dl_reps, seed))
        finally:
            crig.close(); col_schema_drop(aux)
    finally:
        rig.close()
    for r in recs: writer.write(r)
    grp = lambda pref: [r for r in recs if r["scenario"].startswith(pref)]
    st = lambda rs: dict(n=len(rs), PASS=sum(r["status"] == PASS for r in rs), FAIL=sum(r["status"] == FAIL for r in rs),
                         INCONCLUSIVE=sum(r["status"] == INCONCLUSIVE for r in rs))
    audits = grp("COV-audit")
    neg = [r for r in audits if r["order"] != "completo"]
    return dict(applicable=True, static=st(grp("COV-static")), audit_positive=st([r for r in audits if r["order"] == "completo"]),
                audit_negative=st(neg), guard_detected=sum(1 for r in neg if r.get("guard_detected")),
                guard_expected=sum(1 for r in neg if r.get("guard_expected")),
                tx=st(grp("TX-")), tx_detail={r["scenario"]: r["status"] for r in grp("TX-")},
                tx5_implication=next((r.get("implication") for r in grp("TX-5")), None),
                collisions_static=st(grp("COL-0") + grp("COL-2")), collisions_scenarios=col, collisions_deadlock=st(grp("COL-4")),
                col4=next(({k: r.get(k) for k in ("reps", "deadlocks")} for r in grp("COL-4")), None))
