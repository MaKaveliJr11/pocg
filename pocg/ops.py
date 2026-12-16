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
  advisory : bloqueos de aviso por recurso, mismo orden R1-R12: C = pg_advisory_xact_lock_shared(clave),
             X = pg_advisory_xact_lock(clave) seguido de SELECT ... FOR NO KEY UPDATE (la fila se escribe despues).
             v0.3.6: clave de 64 bits = ((rango<<3)|sub)<<56 | hash56 (sql/schema.sql, docs/DECISIONES_v036.md §4): el
             orden numerico de la clave es el orden global (rango, sub); cada tabla tiene su (rango, sub) en TABLE_NS.
             K-1 (v0.3.6): un paso "por id" (SELECT id FROM t WHERE id=%s) bloquea la clave del PARAMETRO, exista o no la
             fila; un paso "por conjunto" deriva las claves de su lectura (descubrir sin bloquear, revalidar bloqueando).
             Dentro de un paso las claves se toman en orden ascendente (pocg_alock, una llamada). Ninguna sentencia del
             chat toma bloqueos de fila compartidos.
Instante efectivo (T-1..T-3, v0.3.6): las comprobaciones y marcas temporales usan pocg_clock() (= clock_timestamp())
tomado en una sentencia POSTERIOR al ultimo bloqueo de la operacion; nunca now() (inicio de la transaccion).
"""
import re
import time, uuid
import psycopg

HOLD = object()
MODE = {"C": "FOR SHARE", "X": "FOR NO KEY UPDATE"}
MECHS = ("rows", "gate", "advisory")
MECH = "rows"
CHAT_OPS = {"F1", "F7", "TURN_END"}            # toman la compuerta en modo compartido
# (rango, subespacio) de cada tabla en la clave de 64 bits. R3 sub 0 = ranura (organizacion, usuario) de K-2.
TABLE_NS = {"organizations": (1, 1), "profiles": (2, 1), "memberships": (3, 1), "classes": (4, 1), "assignments": (5, 1),
            "invitations": (6, 1), "class_join_codes": (6, 2), "class_enrollments": (7, 1), "conversations": (8, 1),
            "help_turns": (9, 1)}
SLOT_NS = (3, 0)
_BY_ID = re.compile(r"^SELECT id FROM (\w+) WHERE id=%s$")
_FROM = re.compile(r"\bFROM (\w+)")
# Solo mutaciones (stage_mutations, MUT-K1): restaura la derivacion de claves de v0.3.5 (por lectura tambien en pasos por id).
LEGACY_BYID_FROM_READ = False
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
        self.t_effective = None        # instante efectivo usado (T-1..T-3), si la operacion lo toma

    # ---- utilidades de pasos ----
    def L(self, c, rank, mode, sql, params=()):
        """Paso de bloqueo segun MECH (se omite si rank esta en skip: solo mutaciones)."""
        if self.label_steps:
            c.execute("SELECT set_config('application_name', %s, false)", (f"{self.name}:{rank}",))
        omitted = rank in self.skip
        if MECH == "advisory" and rank != "R0":
            table = _FROM.search(sql).group(1)
            r, sub = TABLE_NS[table]
            if r != int(rank[1:]):
                raise AssertionError(f"protocolo: {self.name} toma {table} (R{r}) en el paso {rank}")
            if not omitted:
                if _BY_ID.match(sql) and not LEGACY_BYID_FROM_READ:          # K-1: clave del parametro
                    c.execute("SELECT pocg_alock(ARRAY[pocg_akey(%s, %s, %s::uuid)], %s)", (r, sub, params[0], mode == "C"))
                else:                                                         # conjunto: claves de la lectura
                    c.execute(f"SELECT pocg_alock(ARRAY(SELECT pocg_akey(%s, %s, id) FROM ({sql}) s), %s)",
                              (r, sub, *params, mode == "C"))
            tail = " FOR NO KEY UPDATE" if (mode == "X" and not omitted) else ""
            rows = c.execute(sql + tail, params).fetchall()
        else:
            rows = c.execute(sql + ("" if omitted else " " + MODE[mode]), params).fetchall()
        self.lock_log.append((rank, mode, "OMITIDO" if omitted else "ok"))
        return rows

    def L_slot(self, c, org, user):
        """K-2: ranura (organizacion, usuario) en R3 X (sub 0). Con `rows`/`gate` no hay fila que bloquear para un par que
        aun no existe: se usa el perfil (R2 X) como sustituto (solo para que el codigo funcione; esos mecanismos estan
        rechazados por C9-7 y no se usan en la bateria v0.3.6)."""
        if self.label_steps:
            c.execute("SELECT set_config('application_name', %s, false)", (f"{self.name}:R3",))
        if "R3S" in self.skip:
            self.lock_log.append(("R3S", "X", "OMITIDO")); return
        if MECH == "advisory":
            c.execute("SELECT pocg_alock(ARRAY[pocg_akey_slot(%s::uuid, %s::uuid)], false)", (org, user))
        else:
            c.execute("SELECT id FROM profiles WHERE id=%s FOR NO KEY UPDATE", (user,))
        self.lock_log.append(("R3S", "X", "ok"))

    def L_ids(self, c, rank, mode, table, ids):
        """Paso de bloqueo sobre una LISTA de ids dada por parametro (existan o no): una sola llamada a pocg_alock,
        claves en orden ascendente; despues, con X, la fila de las que existan (FOR NO KEY UPDATE)."""
        if self.label_steps:
            c.execute("SELECT set_config('application_name', %s, false)", (f"{self.name}:{rank}",))
        omitted = rank in self.skip
        r, sub = TABLE_NS[table]
        assert r == int(rank[1:]), f"protocolo: {table} no es {rank}"
        sql = f"SELECT id FROM {table} WHERE id = ANY(%s::uuid[]) ORDER BY id"
        if MECH == "advisory":
            if not omitted:
                c.execute("SELECT pocg_alock(ARRAY(SELECT pocg_akey(%s, %s, u) FROM unnest(%s::uuid[]) u), %s)",
                          (r, sub, list(ids), mode == "C"))
            rows = c.execute(sql + (" FOR NO KEY UPDATE" if mode == "X" and not omitted else ""), (list(ids),)).fetchall()
        else:
            rows = c.execute(sql + ("" if omitted else " " + MODE[mode]), (list(ids),)).fetchall()
        self.lock_log.append((rank, mode, "OMITIDO" if omitted else "ok"))
        return rows

    def clock(self, c):
        """Instante efectivo: SIEMPRE en una sentencia posterior al ultimo bloqueo de la operacion."""
        return self.RD(c, "SELECT pocg_clock()")[0][0]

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
                    locks=list(self.lock_log), t_effective=(self.t_effective.isoformat() if self.t_effective else None))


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
            yield HOLD                       # K-1: la ruta NOT_FOUND retiene R3 X sobre el id pedido (prueba K1-NF)
            return "NOT_FOUND"
        st = self.RD(c, "SELECT status, role, anonymized_at IS NOT NULL FROM memberships WHERE id=%s", (M,))[0]  # 2 RD
        status, role, anon = st
        if role == "org_admin":
            yield HOLD
            return "NOT_ELIGIBLE"                                                                   # K-8
        if anon:
            yield HOLD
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
            t = self.clock(c)                                                                        # T-1: instante efectivo
            p1a, p1p = self.RD(c,                                                                    # 7 RD P1
                "SELECT count(*) FILTER (WHERE e.status='active'), count(*) FILTER (WHERE e.status='pending') "
                "FROM class_enrollments e JOIN classes k ON k.id=e.class_id "
                "WHERE e.student_membership_id=%s AND e.status IN ('active','pending') AND k.status='active'", (M,))[0]
            p2 = self.RD(c,                                                                           # 7 RD P2
                "SELECT count(*) FROM help_turns h JOIN conversations v ON v.id=h.conversation_id "
                "WHERE v.student_membership_id=%s AND h.status='reserved' AND h.expires_at > %s", (M, t))[0][0]
            if p1a > 0:
                return "DEFERRED(active_enrollment)"                                                # 8
            if p1p > 0:
                return "DEFERRED(pending_enrollment)"
            if p2 > 0:
                return "DEFERRED(in_flight_turn)"
            if auth is None:
                return "DEFERRED(not_authorized)"
            c.execute("UPDATE class_enrollments SET status='removed', removal_reason='anonymization_residual', "
                      "removed_at=%s WHERE id = ANY(%s::uuid[]) AND status <> 'removed'", (t, enr_ids))   # 9 K-7
            c.execute("UPDATE memberships SET status='removed', anonymized_at=%s, anonymize_origin=%s "
                      "WHERE id=%s", (t, origin, M))
            self.t_effective = t
            return "ANONYMIZED"
        # profesor
        self.L(c, "R6", "X", "SELECT id FROM invitations WHERE membership_id=%s ORDER BY id", (M,))  # 3
        yield HOLD
        t = self.clock(c)                                                                            # T-1 (profesor)
        p1 = self.RD(c, "SELECT count(*) FROM classes WHERE teacher_membership_id=%s AND status='active'", (M,))[0][0]  # 4
        if p1 > 0:
            return "DEFERRED(active_class)"
        if auth is None:
            return "DEFERRED(not_authorized)"
        c.execute("UPDATE memberships SET status='removed', anonymized_at=%s, anonymize_origin=%s WHERE id=%s",
                  (t, origin, M))
        self.t_effective = t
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
        t = self.clock(c)                                                                            # T-2
        self.t_effective = t
        cd = self.RD(c, "SELECT status, expires_at > %s FROM class_join_codes WHERE id=%s", (t, code))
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
        t = self.clock(c)                                                    # T-3: despues de R8, su ultimo bloqueo
        self.t_effective = t
        c.execute("INSERT INTO help_turns (id, conversation_id, status, expires_at) "
                  "VALUES (%s,%s,'reserved', %s + interval '10 minutes')", (uuid.uuid4(), conv, t))
        yield HOLD
        return "OK"


class M1(Op):
    """K-2 (v0.3.6): alta o reactivacion de membresia, nucleo comun de B3/C6 (crear o reactivar), A4 (reactivar) y B5.
    docs/DECISIONES_v036.md §2.2:
      L(R1,C,org)  L(R3,X,RANURA(org,usuario))  RD descubrir membresia viva  L(R3,X,{descubierta, id nuevo})  HOLD
      RD releer: viva+active -> ALREADY_MEMBER; viva+removed/suspended -> REACTIVATED; ninguna o ya anonimizada -> CREATED
      [klass] L(R4,C,K) RD clase activa -> INSERT inscripcion `enroll_status` (B3 / C6 de clase)
    Anonimizar es terminal: nunca se reactiva una membresia con anonymized_at."""
    name = "M1"
    gate_param = "org_member"
    def gate_key(self):
        return "member", self.p.get("org_member") or self.p["new_id"]
    def body(self, c):
        org, user, new_id = self.p["org"], self.p["profile"], self.p["new_id"]
        role, target = self.p.get("role", "student"), self.p.get("target_status", "active")
        K = self.p.get("klass")
        self.L(c, "R1", "C", "SELECT id FROM organizations WHERE id=%s", (org,))
        self.L_slot(c, org, user)
        found = self.RD(c, "SELECT id FROM memberships WHERE organization_id=%s AND user_id=%s AND anonymized_at IS NULL",
                        (org, user))
        ids = sorted({str(new_id)} | {str(r[0]) for r in found})
        self.L_ids(c, "R3", "X", "memberships", ids)   # descubierta + id nuevo, por parametro (K-1), en UNA llamada
        if K is not None:
            self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        yield HOLD
        o = self.RD(c, "SELECT status FROM organizations WHERE id=%s", (org,))
        if not o or o[0][0] != "active":
            return "ORG_UNAVAILABLE"
        if K is not None:
            k = self.RD(c, "SELECT status FROM classes WHERE id=%s AND organization_id=%s", (K, org))
            if not k or k[0][0] != "active":
                return "CLASS_INVALID"
        cur = self.RD(c, "SELECT id, status, anonymized_at IS NOT NULL FROM memberships WHERE id = ANY(%s::uuid[]) "
                         "AND organization_id=%s AND user_id=%s ORDER BY anonymized_at IS NOT NULL, id", (ids, org, user))
        live = [r for r in cur if not r[2] or self.p.get("_mut_reactivate_anonymized")]
        if live:
            mid, st = live[0][0], live[0][1]
            if st == "active" and not live[0][2]:
                res = "ALREADY_MEMBER"
            else:
                c.execute("UPDATE memberships SET status=%s WHERE id=%s", (target, mid))
                res = "REACTIVATED"
        else:
            mid = new_id
            c.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,%s,%s)",
                      (mid, org, user, role, target))
            res = "CREATED"
        self.member_id = mid
        if K is not None and res != "ALREADY_MEMBER":
            c.execute("INSERT INTO class_enrollments (id, class_id, student_membership_id, status) VALUES (%s,%s,%s,%s) "
                      "ON CONFLICT (class_id, student_membership_id) DO NOTHING",
                      (uuid.uuid4(), K, mid, self.p.get("enroll_status", "active")))
        return res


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
        t = self.clock(c)
        c.execute("UPDATE class_enrollments SET status='removed', removal_reason='manual', removed_at=%s "
                  "WHERE id=%s AND status <> 'removed'", (t, E))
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


def j_expire_batch_ref(c, limit=1000):
    """Como j_expire_batch, devolviendo tambien el instante de referencia del lote (now() de SU transaccion, el mismo que
    usa el predicado): (t_ref, ids). A-2: la comprobacion final se hace contra este instante, no contra uno posterior."""
    c.execute("BEGIN ISOLATION LEVEL READ COMMITTED")
    try:
        t_ref = c.execute("SELECT now()").fetchone()[0]
        ids = [r[0] for r in c.execute(J_EXPIRE_SQL, (limit,)).fetchall()]
    except Exception:
        c.execute("ROLLBACK"); raise
    c.execute("COMMIT")
    return t_ref, ids


def j_expire_all(c, limit=1000):
    total = 0
    while True:
        n = len(j_expire_batch(c, limit))
        total += n
        if n < limit:
            return total


def j_expire_all_ref(c, limit=1000):
    """Pasada completa; devuelve [(t_ref, ids)] de cada lote. El ultimo lote es el que devolvio menos de `limit`."""
    out = []
    while True:
        t_ref, ids = j_expire_batch_ref(c, limit)
        out.append((t_ref, ids))
        if len(ids) < limit:
            return out
