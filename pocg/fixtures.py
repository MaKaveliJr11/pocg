"""Datos de prueba (C.4). Cada iteracion crea filas con identificadores NUEVOS (una organizacion por iteracion)."""
import uuid
from types import SimpleNamespace as NS


def U():
    return uuid.uuid4()


def base(c, ids=None):
    """Contenido comun: org A; profesores P1, PM; estudiantes S1,S2,S3; clases K1 (active, P1), K2 (archived, PM),
    K3 (active, P1); actividad T1 en K1 publicada. Devuelve NS con los ids.
    `ids` permite fijar ids concretos (pruebas de colision de claves de aviso); siempre son ids nuevos."""
    x = NS(org=U(), P1=U(), PM=U(), S1=U(), S2=U(), S3=U(), K1=U(), K2=U(), K3=U(), T1=U(),
           prof_S1=U(), prof_P1=U(), prof_PM=U())
    for k, v in (ids or {}).items():
        setattr(x, k, v)
    with c.pipeline():
        c.execute("INSERT INTO organizations VALUES (%s,'active')", (x.org,))
        for p in (x.prof_S1, x.prof_P1, x.prof_PM):
            c.execute("INSERT INTO profiles VALUES (%s,'active')", (p,))
        for m, role, prof in ((x.P1, "teacher", x.prof_P1), (x.PM, "teacher", x.prof_PM),
                              (x.S1, "student", x.prof_S1), (x.S2, "student", None), (x.S3, "student", None)):
            c.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,%s,'active')",
                      (m, x.org, prof, role))
        for k, t, st in ((x.K1, x.P1, "active"), (x.K2, x.PM, "archived"), (x.K3, x.P1, "active")):
            c.execute("INSERT INTO classes (id, organization_id, teacher_membership_id, status) VALUES (%s,%s,%s,%s)",
                      (k, x.org, t, st))
        c.execute("INSERT INTO assignments VALUES (%s,%s,'published')", (x.T1, x.K1))
    return x


def make_pending_activation(c, x):
    """v0.3.8 (X1, V13): deja S1 como activacion pendiente: un perfil NUEVO 'provisioned' (nunca estuvo activo) y S1 'pending'
    de ese perfil; x.prof_S1 pasa a ser el perfil nuevo. Sustituye al modelo D-4 de v0.3.7 (S1 'suspended' + degradar el
    perfil a 'pending'), que T-V13-1 prohibe: un perfil nunca vuelve a 'provisioned'."""
    newp = U()
    c.execute("INSERT INTO profiles VALUES (%s,'provisioned')", (newp,))
    c.execute("UPDATE memberships SET user_id=%s, status='pending' WHERE id=%s", (newp, x.S1))
    x.prof_S1 = newp
    return x


def add_code(c, x, klass=None, max_uses=None, use_count=0, status="active", expires="now()+interval '1 day'"):
    """v0.3.8 DA-4: max_uses NULL (ilimitado) por defecto (DISENO_v038 §8, datos)."""
    x.code = U()
    c.execute(f"INSERT INTO class_join_codes (id, class_id, status, expires_at, use_count, max_uses) VALUES (%s,%s,%s,{expires},%s,%s)",
              (x.code, klass or x.K1, status, use_count, max_uses))


def set_mode(c, org, mode):
    """v0.3.8: modo de canje de la organizacion (fixture, sin guardia)."""
    c.execute("UPDATE organizations SET mode=%s WHERE id=%s", (mode, org))


def add_invitation(c, x, klass=None, member=None, expires="now() + interval '1 day'", status="pending"):
    """v0.3.8 DA-2: expires_at obligatorio (por defecto, vigente un dia: DISENO_v038 §15)."""
    x.inv = U()
    c.execute(f"INSERT INTO invitations (id, class_id, membership_id, status, expires_at) VALUES (%s,%s,%s,%s,{expires})",
              (x.inv, klass or x.K1, member or x.S1, status))


def add_enrollment(c, x, student, klass, status="active"):
    e = U()
    c.execute("INSERT INTO class_enrollments (id, class_id, student_membership_id, status) VALUES (%s,%s,%s,%s)",
              (e, klass, student, status))
    return e


def add_conversation(c, x, student, assignment=None):
    cv = U()
    c.execute("INSERT INTO conversations (id, assignment_id, student_membership_id) VALUES (%s,%s,%s)",
              (cv, assignment or x.T1, student))
    return cv


def add_turn(c, conv, status="reserved", expires="now()+interval '10 minutes'"):
    """`expires` es una expresion SQL fija del arnes (no entrada externa)."""
    t = U()
    c.execute(f"INSERT INTO help_turns (id, conversation_id, status, expires_at) VALUES (%s,%s,%s, {expires})",
              (t, conv, status))
    return t
