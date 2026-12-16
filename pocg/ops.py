"""Operaciones simplificadas de C.5 (SQL de PRUEBA, no de produccion).

Cada operacion es un generador: ejecuta pasos y emite HOLD en el punto "ultimo bloqueo propio".
  start()  -> BEGIN + pasos hasta HOLD (reteniendo bloqueos)
  finish() -> pasos restantes + COMMIT
  run_all  -> ambos
Notacion de bloqueos: L(Rn, C|X, fila): C = compartido, X = exclusivo.
Cada paso de bloqueo fija application_name = '<Op>:Rn' para que el observador sepa en que paso espera.

Mecanismo de bloqueo (MECH, fijado por el arnes con --lock-mech; v0.3.1 §3.1):
  rows     : (mecanismo aprobado en v0.3.4) C = SELECT ... FOR SHARE, X = SELECT ... FOR NO KEY UPDATE.
  gate     : compuerta unica por organizacion: paso R0 sobre la fila de organizations de la organizacion del actor,
             COMPARTIDA (FOR SHARE) para el chat (F1, F7, TURN_END) y EXCLUSIVA (FOR NO KEY UPDATE) para todo cambio de
             estado; despues, los mismos pasos R1-R12 de `rows`.
  advisory : bloqueos de aviso por recurso, mismo orden R1-R12: C = pg_advisory_xact_lock_shared(ns, clave),
             X = pg_advisory_xact_lock(ns, clave) seguido de SELECT ... FOR NO KEY UPDATE (la fila se escribe despues).
             ns = numero de rango (R1=1 ... R9=9) => no hay colisiones entre tablas; clave = pocg_akey(id) (32 bits de md5).
             Dentro de un paso las claves se toman en orden ascendente de CLAVE (no de id), de modo que una colision de
             hash no invierte el orden global. Ninguna sentencia del chat toma bloqueos de fila compartidos.
"""
import time, uuid
import psycopg

HOLD = object()
MODE = {"C": "FOR SHARE", "X": "FOR NO KEY UPDATE"}
MECHS = ("rows", "gate", "advisory")
MECH = "rows"
CHAT_OPS = {"F1", "F7", "TURN_END"}            # toman la compuerta en modo compartido
GATE_SQL = {
    "member": "SELECT o.id FROM organizations o JOIN memberships m ON m.organization_id = o.id WHERE m.id=%s",
    "conversation": ("SELECT o.id FROM organizations o JOIN memberships m ON m.organization_id = o.id "
                     "JOIN conversations v ON v.student_membership_id = m.id WHERE v.id=%s"),
}


def set_mech(m):
    global MECH
    if m not in MECHS:
        raise ValueError(m)
    MECH = m


class Op:
    name = "op"

    def __init__(self, skip=(), label_steps=True, **params):
        self.skip = set(skip)          # rangos cuyo bloqueo se OMITE (solo para mutaciones)
        self.label_steps = label_steps
        self.p = params
        self.result = None
        self.done = False
        self.error = None
        self.sqlstate = None
        self.xid = None
        self.commit_ts = None
        self.t_start = self.t_end = None
        self.lock_log = []             # (rango, modo, ok) pasos de bloqueo realmente emitidos

    # ---- utilidades de pasos ----
    def L(self, c, rank, mode, sql, params=()):
        """Paso de bloqueo segun MECH (se omite si rank esta en skip: solo mutaciones)."""
        if self.label_steps:
            c.execute("SELECT set_config('application_name', %s, false)", (f"{self.name}:{rank}",))
        omitted = rank in self.skip
        if MECH == "advisory" and rank != "R0":
            if not omitted:
                ns = int(rank[1:])
                keys = [r[0] for r in c.execute(f"SELECT DISTINCT pocg_akey(id) AS k FROM ({sql}) s ORDER BY 1", params).fetchall()]
                fn = "pg_advisory_xact_lock_shared" if mode == "C" else "pg_advisory_xact_lock"
                for k in keys:
                    c.execute(f"SELECT {fn}(%s, %s)", (ns, k))
            tail = " FOR NO KEY UPDATE" if (mode == "X" and not omitted) else ""
            rows = c.execute(sql + tail, params).fetchall()
        else:
            rows = c.execute(sql + ("" if omitted else " " + MODE[mode]), params).fetchall()
        self.lock_log.append((rank, mode, "OMITIDO" if omitted else "ok"))
        return rows

    def _gate(self, c):
        """Paso R0 de la compuerta por organizacion (solo MECH == 'gate')."""
        kind, key = self.gate_key()
        mode = "C" if self.name in CHAT_OPS else "X"
        self.L(c, "R0", mode, GATE_SQL[kind], (key,))

    def gate_key(self):
        return "member", self.p[self.gate_param]

    gate_param = "student"

    def _body(self, c):
        if MECH == "gate":
            self._gate(c)
        return (yield from self.body(c))

    def RD(self, c, sql, params=()):
        if self.label_steps:
            c.execute("SELECT set_config('application_name', %s, false)", (f"{self.name}:RD",))
        return c.execute(sql, params).fetchall()

    def body(self, c):
        raise NotImplementedError

    # ---- ciclo de vida ----
    def start(self, c):
        self.t_start = time.monotonic()
        try:
            c.execute("BEGIN ISOLATION LEVEL READ COMMITTED")
            self.xid = c.execute("SELECT pg_current_xact_id()::xid::text").fetchone()[0]
            self.gen = self._body(c)
            return self._advance()
        except psycopg.Error as e:
            return self._fail(c, e)

    def _advance(self):
        try:
            while True:
                if next(self.gen) is HOLD:
                    return "held"
        except StopIteration as e:
            self.result = e.value
            self.done = True
            return "done"

    def finish(self, c):
        try:
            if not self.done:
                self._advance()
            c.execute("COMMIT")
            self.commit_ts = c.execute(
                "SELECT extract(epoch FROM pg_xact_commit_timestamp(%s::xid))::float8", (self.xid,)).fetchone()[0]
        except psycopg.Error as e:
            self._fail(c, e)
        self.t_end = time.monotonic()
        return self.outcome()

    def _fail(self, c, e):
        self.sqlstate = e.sqlstate
        self.error = f"{type(e).__name__}: {str(e).splitlines()[0][:200]}"
        try:
            c.execute("ROLLBACK")
        except Exception:
            pass
        self.done = True
        return "error"

    def run_hold(self, c):
        st = self.start(c)
        return dict(state=st, **self.outcome())

    def run_rest(self, c):
        return self.finish(c)

    def run_all(self, c):
        self.start(c)
        return self.finish(c)

    def outcome(self):
        return dict(op=self.name, result=self.result, sqlstate=self.sqlstate, error=self.error,
                    xid=self.xid, commit_ts=self.commit_ts, t_start=self.t_start, t_end=self.t_end,
                    locks=list(self.lock_log))


# ---------------------------------------------------------------- E8a
class E8a(Op):
    """E8a (membresia M). Estudiante: R3 X, R4 C (clases enlazadas), R6 X, R7 X. Profesor: R3 X, R6 X."""
    name = "E8a"
    gate_param = "member"

    def body(self, c):
        M = self.p["member"]
        auth = self.p.get("authorization", "config_express")   # P3 se recibe como parametro
        origin = self.p.get("origin", "config_express")
        rows = self.L(c, "R3", "X", "SELECT id FROM memberships WHERE id=%s", (M,))              # 1 L(R3,X,M)
        if not rows:
            return "NOT_FOUND"
        st = self.RD(c, "SELECT status, role, anonymized_at IS NOT NULL FROM memberships WHERE id=%s", (M,))[0]  # 2 RD
        status, role, anon = st
        if role == "org_admin":
            return "NOT_ELIGIBLE"                                                                   # K-8
        if anon:
            return "ALREADY_ANONYMIZED"
        if role == "student":
            enr = self.RD(c, "SELECT id, class_id FROM class_enrollments WHERE student_membership_id=%s "
                             "AND status <> 'removed' ORDER BY id", (M,))                           # 3 RD
            enr_ids = [r[0] for r in enr]
            cls_ids = sorted({r[1] for r in enr})
            self.L(c, "R4", "C", "SELECT id FROM classes WHERE id = ANY(%s::uuid[]) ORDER BY id", (cls_ids,))   # 4
            self.L(c, "R6", "X", "SELECT id FROM invitations WHERE membership_id=%s ORDER BY id", (M,))         # 5
            self.L(c, "R7", "X", "SELECT id FROM class_enrollments WHERE id = ANY(%s::uuid[]) ORDER BY id",
                   (enr_ids,))                                                                       # 6
            yield HOLD
            p1a, p1p = self.RD(c,                                                                    # 7 RD P1
                "SELECT count(*) FILTER (WHERE e.status='active'), count(*) FILTER (WHERE e.status='pending') "
                "FROM class_enrollments e JOIN classes k ON k.id=e.class_id "
                "WHERE e.student_membership_id=%s AND e.status IN ('active','pending') AND k.status='active'", (M,))[0]
            p2 = self.RD(c,                                                                           # 7 RD P2
                "SELECT count(*) FROM help_turns h JOIN conversations v ON v.id=h.conversation_id "
                "WHERE v.student_membership_id=%s AND h.status='reserved' AND h.expires_at > now()", (M,))[0][0]
            if p1a > 0:
                return "DEFERRED(active_enrollment)"                                                # 8
            if p1p > 0:
                return "DEFERRED(pending_enrollment)"
            if p2 > 0:
                return "DEFERRED(in_flight_turn)"
            if auth is None:
                return "DEFERRED(not_authorized)"
            c.execute("UPDATE class_enrollments SET status='removed', removal_reason='anonymization_residual', "
                      "removed_at=now() WHERE id = ANY(%s::uuid[]) AND status <> 'removed'", (enr_ids,))   # 9 K-7
            c.execute("UPDATE memberships SET status='removed', anonymized_at=now(), anonymize_origin=%s "
                      "WHERE id=%s", (origin, M))
            return "ANONYMIZED"
        # profesor
        self.L(c, "R6", "X", "SELECT id FROM invitations WHERE membership_id=%s ORDER BY id", (M,))  # 3
        yield HOLD
        p1 = self.RD(c, "SELECT count(*) FROM classes WHERE teacher_membership_id=%s AND status='active'", (M,))[0][0]  # 4
        if p1 > 0:
            return "DEFERRED(active_class)"
        if auth is None:
            return "DEFERRED(not_authorized)"
        c.execute("UPDATE memberships SET status='removed', anonymized_at=now(), anonymize_origin=%s WHERE id=%s",
                  (origin, M))
        return "ANONYMIZED"


# ---------------------------------------------------------------- operaciones concurrentes
class C1(Op):
    """Crear clase (profesor M): L(R1,C,org) L(R3,C,M) RD insertar."""
    name = "C1"
    gate_param = "teacher"
    def body(self, c):
        org, M = self.p["org"], self.p["teacher"]
        self.L(c, "R1", "C", "SELECT id FROM organizations WHERE id=%s", (org,))
        self.L(c, "R3", "C", "SELECT id FROM memberships WHERE id=%s", (M,))
        yield HOLD
        r = self.RD(c, "SELECT status, role FROM memberships WHERE id=%s", (M,))
        if not r or r[0] != ("active", "teacher"):
            return "TEACHER_INVALID"
        c.execute("INSERT INTO classes (id, organization_id, teacher_membership_id, status) VALUES (%s,%s,%s,'active')",
                  (self.p.get("new_class") or uuid.uuid4(), org, M))
        return "OK"


class C3(Op):
    """Desarchivar (clase K, titular T): L(R3,C,T) L(R4,X,K) RD cambia K a active. C3 exige titular activo."""
    name = "C3"
    gate_param = "teacher"
    def body(self, c):
        T, K = self.p["teacher"], self.p["klass"]
        self.L(c, "R3", "C", "SELECT id FROM memberships WHERE id=%s", (T,))
        self.L(c, "R4", "X", "SELECT id FROM classes WHERE id=%s", (K,))
        yield HOLD
        t = self.RD(c, "SELECT status, role FROM memberships WHERE id=%s", (T,))
        if not t or t[0] != ("active", "teacher"):
            return "TEACHER_INVALID"
        k = self.RD(c, "SELECT status, teacher_membership_id FROM classes WHERE id=%s", (K,))
        if not k or k[0][0] != "archived" or k[0][1] != T:
            return "CLASS_INVALID"
        c.execute("UPDATE classes SET status='active' WHERE id=%s", (K,))
        return "OK"


class C4(Op):
    """Reasignar K a M: L(R3,C,M) L(R4,X,K) RD cambia titular."""
    name = "C4"
    gate_param = "new_teacher"
    def body(self, c):
        M, K = self.p["new_teacher"], self.p["klass"]
        self.L(c, "R3", "C", "SELECT id FROM memberships WHERE id=%s", (M,))
        self.L(c, "R4", "X", "SELECT id FROM classes WHERE id=%s", (K,))
        yield HOLD
        r = self.RD(c, "SELECT status, role FROM memberships WHERE id=%s", (M,))
        if not r or r[0] != ("active", "teacher"):
            return "TEACHER_INVALID"
        c.execute("UPDATE classes SET teacher_membership_id=%s WHERE id=%s", (M, K))
        return "OK"


class C6(Op):
    """Canjear codigo: L(R3,X,S) L(R4,C,K) L(R6,X,codigo) RD inserta pending, suma uso."""
    name = "C6"
    def body(self, c):
        S, K, code = self.p["student"], self.p["klass"], self.p["code"]
        self.L(c, "R3", "X", "SELECT id FROM memberships WHERE id=%s", (S,))
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        self.L(c, "R6", "X", "SELECT id FROM class_join_codes WHERE id=%s", (code,))
        yield HOLD
        s = self.RD(c, "SELECT status, role FROM memberships WHERE id=%s", (S,))
        k = self.RD(c, "SELECT status FROM classes WHERE id=%s", (K,))
        cd = self.RD(c, "SELECT status, expires_at > now() FROM class_join_codes WHERE id=%s", (code,))
        if not s or s[0] != ("active", "student") or not k or k[0][0] != "active" or not cd or cd[0] != ("active", True):
            return "CODE_INVALID"
        n = c.execute("INSERT INTO class_enrollments (id, class_id, student_membership_id, status) "
                      "VALUES (%s,%s,%s,'pending') ON CONFLICT (class_id, student_membership_id) DO NOTHING",
                      (uuid.uuid4(), K, S)).rowcount
        if n == 0:
            return "ALREADY_ENROLLED"
        c.execute("UPDATE class_join_codes SET use_count = use_count + 1 WHERE id=%s", (code,))
        return "OK"


class C7(Op):
    """Anadir estudiante a K: L(R3,C,S) L(R4,C,K) RD inserta active."""
    name = "C7"
    def body(self, c):
        S, K = self.p["student"], self.p["klass"]
        self.L(c, "R3", "C", "SELECT id FROM memberships WHERE id=%s", (S,))
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        yield HOLD
        s = self.RD(c, "SELECT status, role FROM memberships WHERE id=%s", (S,))
        if not s or s[0] != ("active", "student"):
            return "NOT_FOUND"
        k = self.RD(c, "SELECT status FROM classes WHERE id=%s", (K,))
        if not k or k[0][0] != "active":
            return "CLASS_INVALID"
        n = c.execute("INSERT INTO class_enrollments (id, class_id, student_membership_id, status) "
                      "VALUES (%s,%s,%s,'active') ON CONFLICT (class_id, student_membership_id) DO NOTHING",
                      (uuid.uuid4(), K, S)).rowcount
        return "OK" if n else "ALREADY_ENROLLED"


class C8(Op):
    """Aprobar inscripcion pending: L(R3,X,S) L(R4,C,K) L(R7,X,inscripcion) RD pasa a active."""
    name = "C8"
    def body(self, c):
        S, K, E = self.p["student"], self.p["klass"], self.p["enrollment"]
        self.L(c, "R3", "X", "SELECT id FROM memberships WHERE id=%s", (S,))
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        self.L(c, "R7", "X", "SELECT id FROM class_enrollments WHERE id=%s", (E,))
        yield HOLD
        s = self.RD(c, "SELECT status, role FROM memberships WHERE id=%s", (S,))
        if not s or s[0] != ("active", "student"):
            return "NOT_FOUND"
        e = self.RD(c, "SELECT status FROM class_enrollments WHERE id=%s", (E,))
        if not e or e[0][0] != "pending":
            return "ENROLLMENT_INVALID"
        c.execute("UPDATE class_enrollments SET status='active' WHERE id=%s", (E,))
        return "OK"


class B3(Op):
    """Aceptar invitacion de clase: L(R1,C,org) L(R3,X,S) L(R4,C,K) L(R6,X,inv) RD inserta active."""
    name = "B3"
    def body(self, c):
        org, S, K, inv = self.p["org"], self.p["student"], self.p["klass"], self.p["invitation"]
        self.L(c, "R1", "C", "SELECT id FROM organizations WHERE id=%s", (org,))
        self.L(c, "R3", "X", "SELECT id FROM memberships WHERE id=%s", (S,))
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        self.L(c, "R6", "X", "SELECT id FROM invitations WHERE id=%s", (inv,))
        yield HOLD
        s = self.RD(c, "SELECT status, role FROM memberships WHERE id=%s", (S,))
        i = self.RD(c, "SELECT status FROM invitations WHERE id=%s", (inv,))
        if not s or s[0] != ("active", "student") or not i or i[0][0] != "pending":
            return "INVITATION_INVALID"
        c.execute("INSERT INTO class_enrollments (id, class_id, student_membership_id, status) "
                  "VALUES (%s,%s,%s,'active') ON CONFLICT (class_id, student_membership_id) DO NOTHING",
                  (uuid.uuid4(), K, S))
        c.execute("UPDATE invitations SET status='accepted' WHERE id=%s", (inv,))
        return "OK"


class B7(Op):
    """Finalizar activacion con clase: L(R2,X,perfil) L(R3,X,S) L(R4,C,K) L(R6,X,inv) RD activa e inscribe.
    Modelo (D-4 en DESVIACIONES): membresia 'suspended' + perfil 'pending' representan "activacion pendiente"."""
    name = "B7"
    def body(self, c):
        prof, S, K, inv = self.p["profile"], self.p["student"], self.p["klass"], self.p["invitation"]
        self.L(c, "R2", "X", "SELECT id FROM profiles WHERE id=%s", (prof,))
        self.L(c, "R3", "X", "SELECT id FROM memberships WHERE id=%s", (S,))
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        self.L(c, "R6", "X", "SELECT id FROM invitations WHERE id=%s", (inv,))
        yield HOLD
        s = self.RD(c, "SELECT status, role FROM memberships WHERE id=%s", (S,))
        i = self.RD(c, "SELECT status FROM invitations WHERE id=%s", (inv,))
        if not s or s[0] != ("suspended", "student") or not i or i[0][0] != "pending":
            return "INVITATION_INVALID"
        c.execute("UPDATE profiles SET account_status='active' WHERE id=%s", (prof,))
        c.execute("UPDATE memberships SET status='active' WHERE id=%s", (S,))
        c.execute("INSERT INTO class_enrollments (id, class_id, student_membership_id, status) "
                  "VALUES (%s,%s,%s,'active') ON CONFLICT (class_id, student_membership_id) DO NOTHING",
                  (uuid.uuid4(), K, S))
        c.execute("UPDATE invitations SET status='accepted' WHERE id=%s", (inv,))
        return "OK"


class F1(Op):
    """F1 simplificada (turno de S): L(R1,C) L(R3,C,S) L(R4,C,K) L(R5,C,T) L(R7,C,inscripcion) RD
    inserta conversacion si no existe, L(R8,X,conversacion), inserta turno reserved. Sin presupuesto (R12).
    La clase puede estar 'archived' (D-3): F1 exige inscripcion active, no clase activa."""
    name = "F1"
    def body(self, c):
        org, S, K, T, E = (self.p[k] for k in ("org", "student", "klass", "assignment", "enrollment"))
        self.L(c, "R1", "C", "SELECT id FROM organizations WHERE id=%s", (org,))
        self.L(c, "R3", "C", "SELECT id FROM memberships WHERE id=%s", (S,))
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        self.L(c, "R5", "C", "SELECT id FROM assignments WHERE id=%s", (T,))
        self.L(c, "R7", "C", "SELECT id FROM class_enrollments WHERE id=%s", (E,))
        r = self.RD(c, "SELECT (SELECT status FROM organizations WHERE id=%s), (SELECT status||role FROM memberships WHERE id=%s), "
                       "(SELECT status FROM class_enrollments WHERE id=%s), (SELECT status FROM assignments WHERE id=%s)",
                    (org, S, E, T))[0]
        if r != ("active", "activestudent", "active", "published"):
            return "NOT_FOUND"
        c.execute("INSERT INTO conversations (id, assignment_id, student_membership_id) VALUES (%s,%s,%s) "
                  "ON CONFLICT (assignment_id, student_membership_id) DO NOTHING", (uuid.uuid4(), T, S))
        conv = self.L(c, "R8", "X", "SELECT id FROM conversations WHERE assignment_id=%s AND student_membership_id=%s",
                      (T, S))[0][0]
        c.execute("INSERT INTO help_turns (id, conversation_id, status, expires_at) "
                  "VALUES (%s,%s,'reserved', now() + interval '10 minutes')", (uuid.uuid4(), conv))
        yield HOLD
        return "OK"


# ---------------------------------------------------------------- auxiliares (no son operaciones del plan)
class TurnTerminator(Op):
    """Termina un turno reservado SIN bloqueos R1-R7 (variante de CON-38): L(R8) L(R9)."""
    name = "TURN_END"
    def gate_key(self):
        return "conversation", self.p["conversation"]
    def body(self, c):
        conv, turn = self.p["conversation"], self.p["turn"]
        self.L(c, "R8", "X", "SELECT id FROM conversations WHERE id=%s", (conv,))
        self.L(c, "R9", "X", "SELECT id FROM help_turns WHERE id=%s", (turn,))
        yield HOLD
        n = c.execute("UPDATE help_turns SET status='committed' WHERE id=%s AND status='reserved'", (turn,)).rowcount
        return "OK" if n else "NOT_RESERVED"     # NOT_RESERVED: ya committed/expired (p. ej. J-expire gano)


class ArchiveClass(Op):
    """Auxiliar de la mezcla: archiva una clase. L(R3,C,titular) L(R4,X,K)."""
    name = "ARCHIVE"
    gate_param = "teacher"
    def body(self, c):
        T, K = self.p["teacher"], self.p["klass"]
        self.L(c, "R3", "C", "SELECT id FROM memberships WHERE id=%s", (T,))
        self.L(c, "R4", "X", "SELECT id FROM classes WHERE id=%s", (K,))
        yield HOLD
        c.execute("UPDATE classes SET status='archived' WHERE id=%s AND status='active' AND teacher_membership_id=%s", (K, T))
        return "OK"


class Unenroll(Op):
    """Auxiliar de la mezcla: quita una inscripcion. L(R3,C,S) L(R4,C,K) L(R7,X,E)."""
    name = "UNENROLL"
    def body(self, c):
        S, K, E = self.p["student"], self.p["klass"], self.p["enrollment"]
        self.L(c, "R3", "C", "SELECT id FROM memberships WHERE id=%s", (S,))
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        self.L(c, "R7", "X", "SELECT id FROM class_enrollments WHERE id=%s", (E,))
        yield HOLD
        c.execute("UPDATE class_enrollments SET status='removed', removal_reason='manual', removed_at=now() "
                  "WHERE id=%s AND status <> 'removed'", (E,))
        return "OK"


class ReadPoll(Op):
    """Lectura tipo F7: L(R3,C,S) L(R4,C,K), sin escritura."""
    name = "F7"
    def body(self, c):
        S, K = self.p["student"], self.p["klass"]
        self.L(c, "R3", "C", "SELECT id FROM memberships WHERE id=%s", (S,))
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        yield HOLD
        return "OK"


# ---------------------------------------------------------------- J-expire (job de caducidad, O-1)
J_EXPIRE_SQL = (
    "WITH c AS (SELECT id FROM help_turns WHERE status='reserved' AND expires_at <= now() "
    "           ORDER BY id LIMIT %s FOR NO KEY UPDATE SKIP LOCKED) "
    "UPDATE help_turns h SET status='expired' FROM c "
    "WHERE h.id = c.id AND h.status='reserved' AND h.expires_at <= now() RETURNING h.id")


def j_expire_batch(c, limit=1000, commit=True):
    """Un lote del job de caducidad, en su propia transaccion (READ COMMITTED).
    Contrato (O-1): pasa a 'expired' solo turnos 'reserved' con expires_at <= now(); salta filas bloqueadas por otra
    transaccion (SKIP LOCKED: nunca espera, no puede participar en un interbloqueo); no toma bloqueos R1-R8 ni de aviso
    porque la transicion reserved-vencido -> expired no cambia ninguna relacion P1/P2 (P2 y V3 ya ignoran el turno vencido).
    Idempotente: repetirlo no cambia nada mas. Devuelve la lista de ids transicionados."""
    c.execute("BEGIN ISOLATION LEVEL READ COMMITTED")
    try:
        ids = [r[0] for r in c.execute(J_EXPIRE_SQL, (limit,)).fetchall()]
    except Exception:
        c.execute("ROLLBACK"); raise
    if commit:
        c.execute("COMMIT")
    return ids


def j_expire_all(c, limit=1000):
    total = 0
    while True:
        n = len(j_expire_batch(c, limit))
        total += n
        if n < limit:
            return total
