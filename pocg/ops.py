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
# Solo mutaciones (stage_rscen, MUT-R1): restaura el defecto H1-H6 de v0.3.6 (una fila existente cuenta como "ya inscrito").
LEGACY_ENROLL_AS_ENROLLED = False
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
        self.enrollment_result = None  # v0.3.7: resultado de la inscripcion (C6, C7, B3, B7, M1 con klass)
        self.reason = None             # v0.3.8: motivo interno (details.reason); NO es contrato publico
        self.membership_status = None  # v0.3.8 C6 (DR5-1, H-1): estado persistido de la membresia en todo resultado T/I
        self.enrollment_status = None  # v0.3.8 C6: estado persistido de la inscripcion en todo resultado T/I
        self.membership_change = None  # v0.3.8 C6: created | reactivated | unchanged (solo en T)
        self._r7 = set()               # v0.3.7: ids de inscripcion con R7 X ya tomado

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

    def L_slot(self, c, org, user, role="student"):
        """K-2: ranura (organizacion, usuario) en R3 X (sub 0). Con `rows`/`gate` no hay fila que bloquear para un par que
        aun no existe: se usa el perfil (R2 X) como sustituto (solo para que el codigo funcione; esos mecanismos estan
        rechazados por C9-7 y no se usan en la bateria v0.3.6)."""
        if self.label_steps:
            c.execute("SELECT set_config('application_name', %s, false)", (f"{self.name}:R3",))
        if "R3S" in self.skip:
            self.lock_log.append(("R3S", "X", "OMITIDO")); return
        if MECH == "advisory":
            c.execute("SELECT pocg_alock(ARRAY[pocg_akey_slot(%s::uuid, %s::uuid, %s)], false)", (org, user, role))   # R-1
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

    def L_cap(self, c, K):
        """v0.3.8 etapa 4c (ENMIENDA E2): clave de capacidad de la clase, R4^2 = pocg_akey(4, 2, K), en X. Va despues de R4 C de K
        y antes de R6/R7 (orden global por clave). Se omite con skip 'R4K' (solo mutaciones)."""
        if self.label_steps:
            c.execute("SELECT set_config('application_name', %s, false)", (f"{self.name}:R4K",))
        omitted = "R4K" in self.skip
        if not omitted:
            if MECH == "advisory":
                c.execute("SELECT pocg_alock(ARRAY[pocg_akey(4, 2, %s::uuid)], false)", (K,))
            else:
                c.execute("SELECT id FROM classes WHERE id=%s FOR NO KEY UPDATE", (K,))
        self.lock_log.append(("R4K", "X", "OMITIDO" if omitted else "ok"))

    def cap_check(self, c, K, t):
        """v0.3.8 etapa 4c (ENMIENDA E2): llamar SOLO en una transicion que sube el recuento (∅/removed -> pending/active), bajo
        R4^2 X y ANTES de cualquier escritura. Devuelve None (hay plaza) o el resultado E ('ENTITLEMENT_LIMIT' / 'INTERNAL')."""
        if self.p.get("_mut_cap_skip"):                                          # MUT-CAP-NOCHECK
            return None
        base = self.RD(c, "SELECT seat_base FROM classes WHERE id=%s", (K,))
        if not base or base[0][0] is None:
            self.reason = "entitlement_not_configured"; return "INTERNAL"
        cmp = ">=" if self.p.get("_mut_pack_expiry_ge") else ">"                 # MUT-PACK-EXPIRY-GE: frontera expires_at = t
        extra = self.RD(c, f"SELECT coalesce(sum(seats), 0) FROM class_seat_packs WHERE class_id=%s AND status='active' "
                           f"AND (expires_at IS NULL OR expires_at {cmp} %s)", (K, t))[0][0]
        counted = ["active"] if self.p.get("_mut_cap_active_only") else ["active", "pending"]   # MUT-CAP-NOCOUNT-PENDING
        n = self.RD(c, "SELECT count(*) FROM class_enrollments WHERE class_id=%s AND status = ANY(%s)", (K, counted))[0][0]
        limit = base[0][0] + extra
        if (n > limit) if self.p.get("_mut_cap_off_by_one") else (n >= limit):  # MUT-CAP-OFF-BY-ONE
            self.reason = "class_seats"; return "ENTITLEMENT_LIMIT"
        return None

    def adds_seat(self, c, K, S):
        """True si asegurar la inscripcion (K, S) la crea o la reactiva (∅ o removed): la unica transicion que consume plaza."""
        if S is None:
            return True
        e = self.RD(c, "SELECT status FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", (K, S))
        return (not e) or e[0][0] == "removed"

    def clock(self, c):
        """Instante efectivo: SIEMPRE en una sentencia posterior al ultimo bloqueo de la operacion."""
        return self.RD(c, "SELECT pocg_clock()")[0][0]

    # ---- v0.3.7 (docs/DECISIONES_v037.md §1): inscripciones. Crear, conservar o reactivar la inscripcion (clase, estudiante).
    def L_enr(self, c, K, members):
        """R7 X de las inscripciones EXISTENTES (K, m), m en `members`, antes de HOLD. Descubrir sin bloquear y bloquear por id
        es seguro: el id de un par (clase, estudiante) es unico (UNIQUE), inmutable (la guardia rechaza cambios de identidad) y
        nunca se borra (DELETE denegado); el estado se relee DESPUES del bloqueo (ensure_enrollment)."""
        rows = self.L(c, "R7", "X", "SELECT id FROM class_enrollments WHERE class_id=%s AND student_membership_id = ANY(%s::uuid[]) "
                                    "ORDER BY id", (K, [str(m) for m in members]))
        self._r7 |= {str(r[0]) for r in rows}

    def ensure_enrollment(self, c, K, S, create_status, transitions):
        """Asegura la inscripcion (K, S) tras HOLD. Sin fila: INSERT `create_status` -> 'CREATED'. Con fila: relee su estado BAJO
        R7 X y aplica transitions[estado] = (estado_nuevo o None si no cambia, resultado). Devuelve (resultado, id, estado_final).
        Una fila que no existia al descubrir (creada despues por otra transaccion; solo posible entre operaciones que comparten R3,
        es decir C7 frente a C7) se bloquea aqui con R7 X, que sigue siendo el ultimo rango de la operacion (orden global intacto).
        D6: al reactivar NO se borran removed_at ni removal_reason (ultima retirada); la PoC no tiene registro de eventos."""
        row = self.RD(c, "SELECT id, status FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", (K, S))
        if not row:
            r = c.execute("INSERT INTO class_enrollments (id, class_id, student_membership_id, status) VALUES (%s,%s,%s,%s) "
                          "ON CONFLICT (class_id, student_membership_id) DO NOTHING RETURNING id",
                          (uuid.uuid4(), K, S, create_status)).fetchone()
            if r:
                return "CREATED", r[0], create_status
            row = self.RD(c, "SELECT id, status FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", (K, S))
        eid = row[0][0]
        if LEGACY_ENROLL_AS_ENROLLED:                                   # MUT-R1: solo mutaciones
            return "ALREADY_ENROLLED", eid, row[0][1]
        if str(eid) not in self._r7:
            self.L(c, "R7", "X", "SELECT id FROM class_enrollments WHERE id=%s", (eid,))
            self._r7.add(str(eid))
            row = self.RD(c, "SELECT id, status FROM class_enrollments WHERE id=%s", (eid,))
        st = row[0][1]
        new, res = transitions[st]
        if new is not None and new != st:
            c.execute("UPDATE class_enrollments SET status=%s WHERE id=%s", (new, eid))
            return res, eid, new
        return res, eid, st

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
                    locks=list(self.lock_log), t_effective=(self.t_effective.isoformat() if self.t_effective else None),
                    enrollment_result=self.enrollment_result, reason=self.reason,
                    membership_status=self.membership_status, enrollment_status=self.enrollment_status,
                    membership_change=self.membership_change)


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
        r = self.RD(c, "SELECT status, role, organization_id FROM memberships WHERE id=%s", (M,))
        if not r or r[0][:2] != ("active", "teacher"):
            return "TEACHER_INVALID"
        if str(r[0][2]) != str(org) and not self.p.get("_mut_h25"):          # 4d H25 (MUT-H25-C1 lo omite)
            return "TEACHER_INVALID"
        c.execute("INSERT INTO classes (id, organization_id, teacher_membership_id, status) VALUES (%s,%s,%s,'active')",
                  (self.p.get("new_class") or uuid.uuid4(), org, M))
        return "OK"


class C3(Op):
    """Desarchivar (clase K, titular T): L(R3,C,T) L(R4,X,K) HOLD.
    v0.3.8 etapa 4d (H26, §11.2): T no es profesor activo -> TEACHER_INVALID; K inexistente o de otra organizacion que T ->
    NOT_FOUND (sin revelar existencia); T no es el titular -> FORBIDDEN; K ya activa -> INVALID_STATE_TRANSITION; OK (T)."""
    name = "C3"
    gate_param = "teacher"
    def body(self, c):
        T, K = self.p["teacher"], self.p["klass"]
        self.L(c, "R3", "C", "SELECT id FROM memberships WHERE id=%s", (T,))
        self.L(c, "R4", "X", "SELECT id FROM classes WHERE id=%s", (K,))
        yield HOLD
        res = _class_owner_check(self, c, T, K, "archived")
        if res == "OK_NOOP":
            return "OK"
        if res:
            return res
        c.execute("UPDATE classes SET status='active' WHERE id=%s", (K,))
        return "OK"


def _class_owner_check(op, c, T, K, need):
    """H26 comun a C3 y ARCHIVE. Devuelve el resultado E o None si K esta en `need` y T es su titular activo."""
    t = op.RD(c, "SELECT status, role, organization_id FROM memberships WHERE id=%s", (T,))
    if not t or t[0][:2] != ("active", "teacher"):
        return "TEACHER_INVALID"
    k = op.RD(c, "SELECT status, teacher_membership_id, organization_id FROM classes WHERE id=%s", (K,))
    if not k or str(k[0][2]) != str(t[0][2]):
        return "NOT_FOUND"
    if str(k[0][1]) != str(T):
        return "FORBIDDEN"
    if k[0][0] != need:
        return "OK_NOOP" if op.p.get("_mut_h26_archive") else "INVALID_STATE_TRANSITION"   # MUT-H26-ARCHIVE: OK sin transicion
    return None


class C4(Op):
    """Reasignar K a M: L(R3,C,M) L(R4,X,K) RD cambia titular."""
    name = "C4"
    gate_param = "new_teacher"
    def body(self, c):
        M, K = self.p["new_teacher"], self.p["klass"]
        self.L(c, "R3", "C", "SELECT id FROM memberships WHERE id=%s", (M,))
        self.L(c, "R4", "X", "SELECT id FROM classes WHERE id=%s", (K,))
        yield HOLD
        # v0.3.8 etapa 4d (§11.2, H25, H26): K inexistente -> NOT_FOUND; M no es profesor activo de la organizacion de K ->
        # TEACHER_INVALID; M ya es el titular -> ALREADY_ASSIGNED (I, sin escrituras); OK (T). Una clase archivada se puede reasignar.
        k = self.RD(c, "SELECT teacher_membership_id, organization_id FROM classes WHERE id=%s", (K,))
        if not k:
            return "NOT_FOUND"
        r = self.RD(c, "SELECT status, role, organization_id FROM memberships WHERE id=%s", (M,))
        if not r or r[0][:2] != ("active", "teacher"):
            return "TEACHER_INVALID"
        if str(r[0][2]) != str(k[0][1]) and not self.p.get("_mut_h25"):        # H25 (MUT-H25-C4 lo omite)
            return "TEACHER_INVALID"
        if str(k[0][0]) == str(M):
            if self.p.get("_mut_h26_idemw"):                                      # MUT-H26-IDEMW: I con escritura
                c.execute("UPDATE classes SET teacher_membership_id=%s WHERE id=%s", (M, K))
            return "OK" if self.p.get("_mut_h26_idem") else "ALREADY_ASSIGNED"   # MUT-H26-IDEM: OK sin transicion
        c.execute("UPDATE classes SET teacher_membership_id=%s WHERE id=%s", (M, K))
        return "OK"


# v0.3.7 (docs/DECISIONES_v037.md): transiciones de inscripcion por operacion. Clave: estado actual de la fila (clase, estudiante);
# valor: (estado nuevo o None si no cambia, resultado). La creacion (sin fila) devuelve el resultado historico 'OK' en C6, C7, B3 y B7
# (contrato de la tabla C.6, que no cambia).
T_C6 = {"active": (None, "ALREADY_ENROLLED"), "pending": (None, "ALREADY_PENDING"), "removed": ("pending", "REACTIVATED_PENDING")}   # D1
T_C7 = {"active": (None, "ALREADY_ENROLLED"), "pending": (None, "ALREADY_PENDING"), "removed": ("active", "REACTIVATED")}           # D2
T_INV = {"active": (None, "ALREADY_ENROLLED"), "pending": ("active", "PROMOTED"), "removed": ("active", "REACTIVATED")}             # D3
# v0.3.8: B7 sin "active": S esta pending, y una inscripcion active de S viola V14, que B7 rechaza ANTES (paso 6, INTERNAL).
T_B7 = {"pending": ("active", "PROMOTED"), "removed": ("active", "REACTIVATED")}
T_M1 = {"active": {"active": (None, "ALREADY_ENROLLED"), "pending": ("active", "PROMOTED"), "removed": ("active", "REACTIVATED")},  # D4
        "pending": {"active": (None, "ALREADY_ENROLLED"), "pending": (None, "ALREADY_PENDING"), "removed": ("pending", "REACTIVATED")}}


class C6(Op):
    """Canjear codigo (v0.3.8, DISENO_v038 §7 y §8). Parametros: profile (actor), code; opcionales klass (si se da, debe ser la
    clase del codigo: H7 de v0.3.7), new_id (id de la membresia si se crea) y, por compatibilidad con las pruebas de v0.3.7,
    student (membresia: el actor es su user_id, columna inmutable).
    Bloqueos (§12.1): R1 C org -> [R1^2 X: capacidad, etapa 4c] -> R2 C perfil -> ranura X (org, perfil) -> R3 X membresia
    (viva de estudiante, o la nueva) -> R4 C clase -> R6 X codigo -> R7 X inscripcion. Codigo inexistente: solo R6 X.
    La clase y la organizacion se descubren desde el codigo sin bloqueo (columnas inmutables).
    Orden (§7.2), con t el instante efectivo: 1 codigo existe, active, expires_at > t; clase y organizacion active ->
    CODE_INVALID; 2 perfil active -> CODE_INVALID; 3 modo: invite_only exige membresia active, los modos con codigo rechazan
    suspended -> CODE_INVALID; 4 V14 de la pareja -> INTERNAL; 5 idempotencia -> ALREADY_ENROLLED / ALREADY_PENDING;
    6 usos (max_uses NULL = ilimitado) -> CODE_INVALID; 7 capacidad (etapa 4c); 8 escritura (§7.1) y exactamente un uso.
    Respuesta (H-1): membership_status y enrollment_status persistidos en todo T/I; membership_change en T."""
    name = "C6"
    def __init__(self, **p):
        p.setdefault("new_id", str(uuid.uuid4()))
        super().__init__(**p)
    def gate_key(self):
        return "member", self.p.get("student") or self.p["new_id"]
    def body(self, c):
        code, new_id, Kp = self.p["code"], self.p["new_id"], self.p.get("klass")
        prof = self.p.get("profile")
        if prof is None and self.p.get("student") is not None:                 # compatibilidad v0.3.7
            u = self.RD(c, "SELECT user_id FROM memberships WHERE id=%s", (self.p["student"],))
            prof = u[0][0] if u else None
        cd0 = self.RD(c, "SELECT d.class_id, k.organization_id FROM class_join_codes d JOIN classes k ON k.id = d.class_id "
                         "WHERE d.id=%s", (code,))                             # descubrimiento sin bloqueo (inmutable)
        m = None
        if not cd0 or prof is None:                                            # G1 (o actor desconocido): solo R6 X
            self.L(c, "R6", "X", "SELECT id FROM class_join_codes WHERE id=%s", (code,))
            yield HOLD
            self.reason = "missing" if not cd0 else "actor_unknown"
            return "CODE_INVALID"
        K, org = cd0[0]
        self.L(c, "R1", "C", "SELECT id FROM organizations WHERE id=%s", (org,))
        self.L(c, "R2", "C", "SELECT id FROM profiles WHERE id=%s", (prof,))
        self.L_slot(c, org, prof, "student")                                   # R-1: ranura del rol estudiante
        live = self.RD(c, "SELECT id FROM memberships WHERE organization_id=%s AND user_id=%s AND role='student' "
                          "AND anonymized_at IS NULL", (org, prof))
        ids = sorted({str(new_id)} | {str(r[0]) for r in live})
        self.L_ids(c, "R3", "X", "memberships", ids)
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        self.L_cap(c, K)                                                         # 4c: R4^2 X (ENMIENDA E2)
        self.L(c, "R6", "X", "SELECT id FROM class_join_codes WHERE id=%s", (code,))
        self.L_enr(c, K, ids)
        yield HOLD
        t = self.clock(c)
        self.t_effective = t
        # paso 1: codigo, clase, organizacion
        cmp = ">=" if self.p.get("_mut_expiry_ge") else ">"                    # MUT-C6-EXPIRY-GE: frontera expires_at = t
        cd = self.RD(c, f"SELECT status, expires_at {cmp} %s, use_count, max_uses FROM class_join_codes WHERE id=%s", (t, code))
        k = self.RD(c, "SELECT status FROM classes WHERE id=%s", (K,))
        o = self.RD(c, "SELECT status, mode FROM organizations WHERE id=%s", (org,))
        if cd[0][0] != "active":
            self.reason = "revoked"; return "CODE_INVALID"
        if not cd[0][1]:
            self.reason = "expired"; return "CODE_INVALID"
        if Kp is not None and str(Kp) != str(K):
            self.reason = "mismatch"; return "CODE_INVALID"
        if k[0][0] != "active":
            self.reason = "class_not_active"; return "CODE_INVALID"
        if o[0][0] != "active":
            self.reason = "org_not_active"; return "CODE_INVALID"
        mode = o[0][1]
        # paso 2: actor
        pf = self.RD(c, "SELECT account_status FROM profiles WHERE id=%s", (prof,))
        if not pf or pf[0][0] != "active":
            self.reason = "profile_not_active"; return "CODE_INVALID"
        # paso 3: autorizacion por modo con la membresia viva DE ESTUDIANTE (R-1: las de otros roles no cuentan)
        mm = self.RD(c, "SELECT id, status, role FROM memberships WHERE organization_id=%s AND user_id=%s AND role='student' "
                        "AND anonymized_at IS NULL", (org, prof))
        m = mm[0] if mm else None
        mst = m[1] if m else None
        if mode == "invite_only" and mst != "active":
            self.reason = "not_authorized"; return "CODE_INVALID"
        if mst == "suspended":
            self.reason = "suspended"; return "CODE_INVALID"
        # paso 4: V14 de la pareja
        e = self.RD(c, "SELECT id, status FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", (K, m[0])) if m else []
        est = e[0][1] if e else None
        if (mst == "pending" and est == "active") or (mst == "removed" and est in ("pending", "active")):
            self.reason = "integrity_v14"; return "INTERNAL"
        # paso 5: idempotencia (ninguna entidad cambia)
        if est in ("active", "pending"):
            if self.p.get("_mut_cap_idem"):                                     # MUT-CAP-IDEM: consulta tambien en filas I (N4)
                capr = self.cap_check(c, K, t)
                if capr:
                    return capr
            self.membership_status, self.enrollment_status = mst, est
            res = "ALREADY_ENROLLED" if est == "active" else "ALREADY_PENDING"
            if self.p.get("_mut_use_idem"):                                     # MUT-USE-IDEM
                c.execute("UPDATE class_join_codes SET use_count = use_count + 1 WHERE id=%s", (code,))
            return res
        # paso 6: usos
        use_count, max_uses = cd[0][2], cd[0][3]
        if self.p.get("_mut_use_null"):                                         # MUT-USE-NULL: NULL tratado como agotado
            available = max_uses is not None and use_count < max_uses
        else:
            available = (max_uses is None) or (use_count < max_uses)
        if not available:
            self.reason = "exhausted"; return "CODE_INVALID"
        # paso 7 (4c, ENMIENDA E2): toda fila T crea o reactiva la inscripcion (sube el recuento) -> consulta el limite
        capr = self.cap_check(c, K, t)
        if capr:
            return capr
        if self.p.get("_hold_after_check"):                                     # punto de retencion A' (solo controles 4c)
            yield HOLD
        # paso 8: escritura
        if m is None:
            mnew = "active" if mode == "code_auto" else "pending"
            c.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'student',%s)",
                      (new_id, org, prof, mnew))
            mid, mfinal, change = new_id, mnew, "created"
        elif mst == "removed":                                                  # X3: reingreso -> pending, tambien code_auto
            c.execute("UPDATE memberships SET status='pending' WHERE id=%s", (m[0],))
            mid, mfinal, change = m[0], "pending", "reactivated"
        else:                                                                   # pending o active: se conserva
            mid, mfinal, change = m[0], mst, "unchanged"
        if self.p.get("_mut_auto_promote") and mode == "code_auto" and mfinal == "pending":   # MUT-C6-AUTO-PROMOTE
            c.execute("UPDATE memberships SET status='active' WHERE id=%s", (mid,)); mfinal = "active"
        if est is None:                                                          # crear la inscripcion
            enew = "active" if (mode == "code_auto" and mfinal == "active" and change != "reactivated") else "pending"
            if self.p.get("_mut_approval_active") and mode == "code_with_approval":           # MUT-C6-APPROVAL-ACTIVE
                enew = "active"
            res, _, efinal = self.ensure_enrollment(c, K, mid, enew, T_C6)
        else:                                                                    # removed -> pending (D1)
            res, _, efinal = self.ensure_enrollment(c, K, mid, "pending", T_C6)
        self.enrollment_result = res
        uses = 2 if (self.p.get("_mut_use_double") and change == "reactivated") else 1          # MUT-USE-DOUBLE
        c.execute("UPDATE class_join_codes SET use_count = use_count + %s WHERE id=%s", (uses, code))
        self.membership_status, self.enrollment_status, self.membership_change = mfinal, efinal, change
        if self.p.get("_mut_status"):                                           # MUT-C6-STATUS: respuesta que no es lo persistido
            self.enrollment_status = "active" if efinal == "pending" else "pending"
        return "OK" if res == "CREATED" else res


class C7(Op):
    """Anadir estudiante a K: L(R3,C,S) L(R4,C,K) [L(R7,X,inscripcion (K,S) si existe)] RD.
    v0.3.7: estudiante de la organizacion de K (H8); D2: removed -> active; pending -> ALREADY_PENDING (sigue el flujo de C8)."""
    name = "C7"
    def body(self, c):
        S, K = self.p["student"], self.p["klass"]
        self.L(c, "R3", "C", "SELECT id FROM memberships WHERE id=%s", (S,))
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        self.L_cap(c, K)                                                         # 4c: R4^2 X
        self.L_enr(c, K, [S])
        yield HOLD
        s = self.RD(c, "SELECT status, role, organization_id FROM memberships WHERE id=%s", (S,))
        if not s or s[0][:2] != ("active", "student"):
            return "NOT_FOUND"
        # v0.3.8 etapa 4d (H24, §11.2): inexistente, ajena activa o ajena archivada -> el MISMO NOT_FOUND (la organizacion se
        # compara ANTES que el estado: no revela existencia ni estado); propia archivada -> CLASS_ARCHIVED.
        k = self.RD(c, "SELECT status, organization_id FROM classes WHERE id=%s", (K,))
        if self.p.get("_mut_h24"):                   # MUT-H24: estado antes que organizacion (orden de v0.3.7)
            if not k: return "NOT_FOUND"
            if k[0][0] != "active": return "CLASS_ARCHIVED"
        if not k or str(s[0][2]) != str(k[0][1]):
            return "NOT_FOUND"
        if k[0][0] != "active":
            return "CLASS_ARCHIVED"
        if self.adds_seat(c, K, S):                  # 4c: ∅/removed -> active consume plaza
            capr = self.cap_check(c, K, self.clock(c))
            if capr:
                return capr
        res, _, _ = self.ensure_enrollment(c, K, S, "active", T_C7)
        self.enrollment_result = res
        return "OK" if res == "CREATED" else res


class C8(Op):
    """Aprobar inscripcion pending (v0.3.8, DISENO_v038 §10, DA-1): [L(R2,C,perfil de S)] L(R3,X,S) L(R4,C,K) L(R7,X,E) HOLD.
    S.user_id se descubre sin bloqueo (columna inmutable: la guardia rechaza su cambio). Orden: E de (K, S) y S de estudiante
    -> si no NOT_FOUND; S active o pending -> si no NOT_FOUND; E pending -> si no INVALID_STATE_TRANSITION (R-2);
    S pending exige perfil active (leido bajo R2 C) -> si no INVALID_STATE_TRANSITION. Escribe E -> active y, si S esta
    pending, S -> active (C8 es, con B7, la unica via que activa una membresia pending)."""
    name = "C8"
    def body(self, c):
        S, K, E = self.p["student"], self.p["klass"], self.p["enrollment"]
        u = self.RD(c, "SELECT user_id FROM memberships WHERE id=%s", (S,))          # descubrimiento sin bloqueo (inmutable)
        prof = u[0][0] if u else None
        if prof is not None:
            self.L(c, "R2", "C", "SELECT id FROM profiles WHERE id=%s", (prof,))
        self.L(c, "R3", "X", "SELECT id FROM memberships WHERE id=%s", (S,))
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        self.L(c, "R7", "X", "SELECT id FROM class_enrollments WHERE id=%s", (E,))
        yield HOLD
        e = self.RD(c, "SELECT status, class_id, student_membership_id FROM class_enrollments WHERE id=%s", (E,))
        if not e or str(e[0][1]) != str(K) or str(e[0][2]) != str(S):
            return "NOT_FOUND"
        s = self.RD(c, "SELECT status, role, anonymized_at IS NOT NULL FROM memberships WHERE id=%s", (S,))
        if not s or s[0][1] != "student" or s[0][2] or s[0][0] not in ("active", "pending"):
            return "NOT_FOUND"
        if e[0][0] != "pending":
            return "INVALID_STATE_TRANSITION"
        if s[0][0] == "pending" and not self.p.get("_mut_no_profile_check"):          # MUT-V13-C8P lo omite
            pf = self.RD(c, "SELECT account_status FROM profiles WHERE id=%s", (prof,)) if prof is not None else []
            if not pf or pf[0][0] != "active":
                self.reason = "profile_not_active"
                return "INVALID_STATE_TRANSITION"
        c.execute("UPDATE class_enrollments SET status='active' WHERE id=%s", (E,))
        if s[0][0] == "pending" and not self.p.get("_mut_no_activate"):                # MUT-V14-C8 lo omite
            c.execute("UPDATE memberships SET status='active' WHERE id=%s", (S,))
        return "OK"


class B3(Op):
    """Aceptar invitacion de clase (v0.3.8, DISENO_v038 §11.2): L(R1,C,org) L(R3,X,S) L(R4,C,K) L(R6,X,inv) [L(R7,X,(K,S))] HOLD.
    Orden, con t el instante efectivo: 1 invitacion existe, pending (no accepted ni revoked), expires_at > t (DA-2), de K y de S;
    2 relaciones: S estudiante active de org, K de org -> si no INVITATION_INVALID; 3 organizacion active -> si no
    ORG_UNAVAILABLE; 4 clase active -> si no INVITATION_INVALID SIN consumir la invitacion. Exitos (D3): la inscripcion queda
    active (OK, REACTIVATED, PROMOTED, ALREADY_ENROLLED) y la invitacion pasa a accepted. B3 no crea membresias (X2)."""
    name = "B3"
    def body(self, c):
        org, S, K, inv = self.p["org"], self.p["student"], self.p["klass"], self.p["invitation"]
        self.L(c, "R1", "C", "SELECT id FROM organizations WHERE id=%s", (org,))
        self.L(c, "R3", "X", "SELECT id FROM memberships WHERE id=%s", (S,))
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        self.L_cap(c, K)                                                         # 4c: R4^2 X
        self.L(c, "R6", "X", "SELECT id FROM invitations WHERE id=%s", (inv,))
        self.L_enr(c, K, [S])
        yield HOLD
        t = self.clock(c)
        self.t_effective = t
        i = self.RD(c, "SELECT status, class_id, membership_id, expires_at > %s FROM invitations WHERE id=%s", (t, inv))
        if not i:
            self.reason = "missing"; return "INVITATION_INVALID"
        if i[0][0] == "accepted":
            self.reason = "consumed"; return "INVITATION_INVALID"
        if i[0][0] == "revoked":
            self.reason = "revoked"; return "INVITATION_INVALID"
        if not i[0][3]:
            self.reason = "expired"; return "INVITATION_INVALID"
        s = self.RD(c, "SELECT status, role, organization_id FROM memberships WHERE id=%s", (S,))
        k = self.RD(c, "SELECT organization_id, status FROM classes WHERE id=%s", (K,))
        if (not s or s[0][:2] != ("active", "student") or not k or str(i[0][1]) != str(K) or str(i[0][2]) != str(S)
                or str(k[0][0]) != str(org) or str(s[0][2]) != str(org)):
            self.reason = "mismatch"; return "INVITATION_INVALID"
        o = self.RD(c, "SELECT status FROM organizations WHERE id=%s", (org,))
        if not o or o[0][0] != "active":
            return "ORG_UNAVAILABLE"
        if k[0][1] != "active":
            self.reason = "class_not_active"; return "INVITATION_INVALID"      # sin consumir la invitacion
        if self.adds_seat(c, K, S):                                             # 4c: sin plaza -> sin consumir la invitacion
            capr = self.cap_check(c, K, t)
            if capr:
                return capr
        res, _, _ = self.ensure_enrollment(c, K, S, "active", T_INV)
        self.enrollment_result = res
        c.execute("UPDATE invitations SET status='accepted' WHERE id=%s", (inv,))
        return "OK" if res == "CREATED" else res


class B7(Op):
    """Finalizar activacion con clase (v0.3.8, DISENO_v038 §6): L(R2,X,P) L(R3,X,S) L(R4,C,K) L(R6,X,I) [L(R7,X,(K,S))] HOLD.
    Modelo X1: perfil 'provisioned' + membresia 'pending' = activacion pendiente (sustituye a D-4: 'pending' + 'suspended').
    Bloqueos (DA-3): L(R1,C,organizacion de S) antes que R2; la organizacion se descubre sin bloqueo (columna inmutable).
    Orden (§6.1), con t el instante efectivo tomado despues del ultimo bloqueo: 1 invitacion existe, pending (no accepted ni
    revoked), expires_at > t (DA-2), de S y de K; 2 relaciones (S estudiante, S.user_id = P, K de la organizacion de S);
    3 organizacion active -> si no ORG_UNAVAILABLE (DA-3); 4 estado de la cuenta; 5 V13 global; 6 V14; 7 clase archivada no se
    rechaza (D5-d); 8 escrituras P -> S -> I -> inscripcion. Las causas de INVITATION_INVALID registran self.reason."""
    name = "B7"
    def body(self, c):
        prof, S, K, inv = self.p["profile"], self.p["student"], self.p["klass"], self.p["invitation"]
        so = self.RD(c, "SELECT organization_id FROM memberships WHERE id=%s", (S,))   # descubrimiento sin bloqueo (inmutable)
        if so:
            self.L(c, "R1", "C", "SELECT id FROM organizations WHERE id=%s", (so[0][0],))
        self.L(c, "R2", "X", "SELECT id FROM profiles WHERE id=%s", (prof,))
        self.L(c, "R3", "X", "SELECT id FROM memberships WHERE id=%s", (S,))
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        self.L_cap(c, K)                                      # 4c: R4^2 X (la activacion puede consumir plaza)
        self.L(c, "R6", "X", "SELECT id FROM invitations WHERE id=%s", (inv,))
        self.L_enr(c, K, [S])
        yield HOLD
        t = self.clock(c)                                     # instante efectivo, despues del ultimo bloqueo (T-2)
        self.t_effective = t
        i = self.RD(c, "SELECT status, class_id, membership_id, expires_at > %s FROM invitations WHERE id=%s", (t, inv))
        if not i:
            self.reason = "missing"; return "INVITATION_INVALID"
        if i[0][0] == "accepted":
            self.reason = "consumed"; return "INVITATION_INVALID"
        if i[0][0] == "revoked":
            self.reason = "revoked"; return "INVITATION_INVALID"
        if not i[0][3]:
            self.reason = "expired"; return "INVITATION_INVALID"
        s = self.RD(c, "SELECT status, role, organization_id, user_id, anonymized_at IS NOT NULL FROM memberships WHERE id=%s", (S,))
        k = self.RD(c, "SELECT organization_id FROM classes WHERE id=%s", (K,))
        if (not s or not k or str(i[0][1]) != str(K) or str(i[0][2]) != str(S) or s[0][1] != "student"
                or str(s[0][3]) != str(prof) or str(k[0][0]) != str(s[0][2])):
            self.reason = "mismatch"; return "INVITATION_INVALID"
        o = self.RD(c, "SELECT status FROM organizations WHERE id=%s", (s[0][2],))
        if not o or o[0][0] != "active":                      # paso 3 (DA-3)
            return "ORG_UNAVAILABLE"
        st, anonymized = s[0][0], s[0][4]
        pf = self.RD(c, "SELECT account_status FROM profiles WHERE id=%s", (prof,))
        if not pf or pf[0][0] != "provisioned" or anonymized:
            self.reason = "not_pending_activation"; return "INVITATION_INVALID"
        if st != "pending":                                   # viva y no pending con P provisioned: V13 rota en la propia S
            self.reason = "integrity_v13"; return "INTERNAL"
        other = self.RD(c, "SELECT 1 FROM memberships WHERE user_id=%s AND anonymized_at IS NULL AND status <> 'pending' "
                           "AND id <> %s LIMIT 1", (prof, S))
        if other and not self.p.get("_mut_no_global"):       # paso 5 (DR5-3): corrupcion previa de P; no repara (MUT-B7-NOGLOBAL lo omite)
            self.reason = "integrity_v13"; return "INTERNAL"
        e = self.RD(c, "SELECT status FROM class_enrollments WHERE class_id=%s AND student_membership_id=%s", (K, S))
        if e and e[0][0] == "active":                         # paso 6: S pending con inscripcion active viola V14
            self.reason = "integrity_v14"; return "INTERNAL"
        if not e or e[0][0] == "removed":                     # 4c: la activacion consume plaza -> todo o nada (sin escrituras)
            capr = self.cap_check(c, K, t)
            if capr:
                return capr
        if not self.p.get("_mut_no_profile"):                 # MUT-V13-B7: activa S sin activar el perfil
            c.execute("UPDATE profiles SET account_status='active' WHERE id=%s", (prof,))
        c.execute("UPDATE memberships SET status='active' WHERE id=%s", (S,))
        res, _, _ = self.ensure_enrollment(c, K, S, "active", T_B7)
        self.enrollment_result = res
        c.execute("UPDATE invitations SET status='accepted' WHERE id=%s", (inv,))
        if self.p.get("_hold_after_writes"):                  # punto de retencion A' (R-B7-UNGUARDED, DISENO_v038 §22.1)
            yield HOLD
        return "OK" if res == "CREATED" else res


class F1(Op):
    """F1 simplificada (turno de S). L(R1,C,org) L(R3,C,S) L(R4,C,K) L(R5,C,T) L(R7,C,inscripcion) -> evaluacion ->
    [inserta conversacion si no existe, L(R8,X,conversacion), inserta turno reserved] HOLD. Sin presupuesto (R12).
    v0.3.8 etapa 4d (DISENO_v038 §11.2, X4; X6): orden de evaluacion
      1 relaciones (K y S de org, T de K, E = (K, S); inexistente o ajena) -> NOT_FOUND
      2 S: no estudiante, anonimizada, pending o removed -> NOT_FOUND; suspended -> ACCOUNT_SUSPENDED
      3 organizacion no activa -> ORG_UNAVAILABLE
      4 inscripcion no active -> NOT_FOUND
      5 clase archivada o actividad no publicada -> ASSIGNMENT_UNAVAILABLE (X6: ya no se escribe con la clase archivada)
      6 clase POR ENCIMA de su limite (ENMIENDA 4c E2, respuesta 2 de Ignacio) -> ENTITLEMENT_LIMIT (reason class_over_capacity):
        los mensajes se bloquean hasta que se vuelva a pagar o se saque a alumnos. Lectura de recuento y limite en UNA
        sentencia (instantanea confirmada); sin R4^2 (no serializa los mensajes de la clase). seat_base NULL: no bloquea.
    Los rechazos llegan a HOLD despues de los bloqueos, como los exitos: R1-R7 compartidos y R8 X de la conversacion si ya existe
    (la ruta de la matriz; sin escribir). Excepcion declarada al instante efectivo: la comprobacion 6 usa pocg_clock() antes de
    R8 X, porque despues de R8 la ruta de exito ya escribio la conversacion y un rechazo dejaria de ser E."""
    name = "F1"
    def body(self, c):
        org, S, K, T, E = (self.p[k] for k in ("org", "student", "klass", "assignment", "enrollment"))
        self.L(c, "R1", "C", "SELECT id FROM organizations WHERE id=%s", (org,))
        self.L(c, "R3", "C", "SELECT id FROM memberships WHERE id=%s", (S,))
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        self.L(c, "R5", "C", "SELECT id FROM assignments WHERE id=%s", (T,))
        self.L(c, "R7", "C", "SELECT id FROM class_enrollments WHERE id=%s", (E,))
        res = self._evaluate(c, org, S, K, T, E)
        if res is not None:                                                  # rechazo: R8 X de la conversacion SI existe
            self.L(c, "R8", "X", "SELECT id FROM conversations WHERE assignment_id=%s AND student_membership_id=%s", (T, S))
            yield HOLD                                                       # (mismos bloqueos que la ruta de exito; no escribe)
            return res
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

    def _evaluate(self, c, org, S, K, T, E):
        m = self.p.get
        g = self.RD(c, "SELECT (SELECT organization_id FROM classes WHERE id=%s), (SELECT organization_id FROM memberships WHERE id=%s), "
                       "(SELECT class_id FROM assignments WHERE id=%s), "
                       "(SELECT class_id::text || '/' || student_membership_id::text FROM class_enrollments WHERE id=%s), "
                       "(SELECT 1 FROM organizations WHERE id=%s)", (K, S, T, E, org))[0]
        if g[4] is None or str(g[0]) != str(org) or str(g[1]) != str(org) or str(g[2]) != str(K) or g[3] != f"{K}/{S}":
            return "NOT_FOUND"                                               # 1 (H18: misma respuesta que inexistente)
        sm = self.RD(c, "SELECT status, role, anonymized_at IS NOT NULL FROM memberships WHERE id=%s", (S,))[0]
        if sm[1] != "student" or sm[2]:
            return "NOT_FOUND"
        if sm[0] == "suspended" and not m("_mut_x4_susp"):                   # MUT-X4-SUSP: suspended como NOT_FOUND
            return "ACCOUNT_SUSPENDED"                                       # 2
        if sm[0] != "active":
            return "NOT_FOUND"
        if self.RD(c, "SELECT status FROM organizations WHERE id=%s", (org,))[0][0] != "active":
            return "ORG_UNAVAILABLE"                                         # 3
        if self.RD(c, "SELECT status FROM class_enrollments WHERE id=%s", (E,))[0][0] != "active":
            return "NOT_FOUND"                                               # 4
        ks = self.RD(c, "SELECT status FROM classes WHERE id=%s", (K,))[0][0]
        ts = self.RD(c, "SELECT status FROM assignments WHERE id=%s", (T,))[0][0]
        if (ks != "active" and not m("_mut_x6_archived")) or ts != "published":   # MUT-X6: escribe con la clase archivada
            return "ASSIGNMENT_UNAVAILABLE"                                  # 5
        if not m("_mut_f1_cap"):                                             # MUT-F1-CAP: no bloquea por cupo excedido
            over = self.RD(c, "SELECT k.seat_base IS NOT NULL AND "
                              "(SELECT count(*) FROM class_enrollments e WHERE e.class_id = k.id AND e.status IN ('pending','active')) > "
                              "k.seat_base + (SELECT coalesce(sum(p.seats), 0) FROM class_seat_packs p WHERE p.class_id = k.id "
                              "AND p.status = 'active' AND (p.expires_at IS NULL OR p.expires_at > pocg_clock())) "
                              "FROM classes k WHERE k.id=%s", (K,))[0][0]
            if over:
                self.reason = "class_over_capacity"; return "ENTITLEMENT_LIMIT"   # 6
        return None


class M1(Op):
    """K-2 (v0.3.6) + v0.3.7: alta o reactivacion de membresia, nucleo comun de B3/C6 (crear o reactivar), A4 (reactivar) y B5.
    docs/DECISIONES_v036.md §2.2 y docs/DECISIONES_v037.md §1.4-§1.5:
      L(R1,C,org)  L(R2,C,perfil)  L(R3,X,RANURA(org,usuario))  RD descubrir membresia viva  L(R3,X,{descubierta, id nuevo})
      [klass] L(R4,C,K) L(R7,X,inscripciones (K, candidatas) existentes)  HOLD
      Validaciones (v0.3.8, DISENO_v038 §11.1): target_status en {active, pending}; active exige perfil active; pending admite
      perfil provisioned o active; klass solo con rol student y target active. Viva pending -> ALREADY_MEMBER (M1 nunca activa);
      viva suspended + target pending -> INVALID_STATE_TRANSITION (DA-6); klass con viva pending -> INVALID_STATE_TRANSITION
      (DA-7). Etapa 4c: membresias por rol (R-1): la ranura, el indice y la busqueda son del ROL pedido; sin ROLE_MISMATCH.
      RD releer (del rol pedido): viva en el estado pedido o
      active -> ALREADY_MEMBER (nunca degrada); viva removed/suspended -> REACTIVATED; ninguna o ya anonimizada -> CREATED.
      [klass] D4: asegura SIEMPRE la inscripcion (tambien con ALREADY_MEMBER); resultado "MEMBRESIA/INSCRIPCION".
    Anonimizar es terminal: nunca se reactiva una membresia con anonymized_at."""
    name = "M1"
    gate_param = "org_member"
    def gate_key(self):
        return "member", self.p.get("org_member") or self.p["new_id"]
    def body(self, c):
        org, user, new_id = self.p["org"], self.p["profile"], self.p["new_id"]
        role, target = self.p.get("role", "student"), self.p.get("target_status", "active")
        K, enroll_status = self.p.get("klass"), self.p.get("enroll_status", "active")
        self.L(c, "R1", "C", "SELECT id FROM organizations WHERE id=%s", (org,))
        self.L(c, "R2", "C", "SELECT id FROM profiles WHERE id=%s", (user,))      # v0.3.7 D5: el estado del perfil decide
        self.L_slot(c, org, user, role)                                          # R-1: ranura por rol
        found = self.RD(c, "SELECT id FROM memberships WHERE organization_id=%s AND user_id=%s AND role=%s AND anonymized_at IS NULL",
                        (org, user, role))
        ids = sorted({str(new_id)} | {str(r[0]) for r in found})
        self.L_ids(c, "R3", "X", "memberships", ids)   # descubierta + id nuevo, por parametro (K-1), en UNA llamada
        if K is not None:
            self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
            self.L_cap(c, K)                                                     # 4c: R4^2 X
            self.L_enr(c, K, ids)
        yield HOLD
        if (target not in ("active", "pending") or role not in ("student", "teacher", "org_admin")
                or enroll_status not in ("active", "pending") or (K is not None and (role != "student" or target != "active"))):
            return "VALIDATION_FAILED"
        pf = self.RD(c, "SELECT account_status FROM profiles WHERE id=%s", (user,))
        if not pf or (target == "active" and pf[0][0] != "active"):
            return "PROFILE_INVALID"
        o = self.RD(c, "SELECT status FROM organizations WHERE id=%s", (org,))
        if not o or o[0][0] != "active":
            return "ORG_UNAVAILABLE"
        if K is not None:
            k = self.RD(c, "SELECT status FROM classes WHERE id=%s AND organization_id=%s", (K, org))
            if not k or k[0][0] != "active":
                return "CLASS_INVALID"
        cur = self.RD(c, "SELECT id, status, anonymized_at IS NOT NULL, role FROM memberships WHERE id = ANY(%s::uuid[]) "
                         "AND organization_id=%s AND user_id=%s AND role=%s ORDER BY anonymized_at IS NOT NULL, id",
                      (ids, org, user, role))
        live = [r for r in cur if not r[2] or self.p.get("_mut_reactivate_anonymized")]
        if K is not None:                                       # 4c: capacidad ANTES de cualquier escritura (todo o nada)
            cand = live[0] if live else None
            blocked = cand is not None and ((cand[1] == "pending" and not cand[2]) or
                                            (cand[1] == "suspended" and target == "pending" and not cand[2]))
            if not blocked and self.adds_seat(c, K, cand[0] if cand else None):
                capr = self.cap_check(c, K, self.clock(c))
                if capr:
                    return capr
        if live:
            mid, st, _, mrole = live[0]                         # R-1: solo la viva del rol pedido (sin ROLE_MISMATCH)
            if st in ("active", "pending") and not live[0][2]:
                if K is not None and st == "pending":          # DA-7: la membresia final debe estar active
                    self.reason = "membership_pending"; return "INVALID_STATE_TRANSITION"
                res = "ALREADY_MEMBER"                          # nunca degrada ni activa
            elif st == "suspended" and target == "pending" and not live[0][2]:
                self.reason = "suspended_to_pending"           # DA-6: violaria V14 si conserva inscripciones active
                return "INVALID_STATE_TRANSITION"
            else:
                c.execute("UPDATE memberships SET status=%s WHERE id=%s", (target, mid))
                res = "REACTIVATED"
        else:
            mid = new_id
            c.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,%s,%s)",
                      (mid, org, user, role, target))
            res = "CREATED"
        self.member_id = mid
        if K is None:
            return res
        eres, _, _ = self.ensure_enrollment(c, K, mid, enroll_status, T_M1[enroll_status])
        self.enrollment_result = eres
        return f"{res}/{eres}"


# ---------------------------------------------------------------- auxiliares (no son operaciones del plan)
class RevokeInvitation(Op):
    """REVOKE_INV (v0.3.8 DA-2; B2 del maestro, auxiliar minima): L(R6,X,inv) HOLD; pending -> revoked (OK);
    otro estado -> INVALID_STATE_TRANSITION; inexistente -> NOT_FOUND."""
    name = "REVOKE_INV"
    def gate_key(self):
        return "member", self.p["invitation"]
    def body(self, c):
        inv = self.p["invitation"]
        self.L(c, "R6", "X", "SELECT id FROM invitations WHERE id=%s", (inv,))
        yield HOLD
        i = self.RD(c, "SELECT status FROM invitations WHERE id=%s", (inv,))
        if not i:
            return "NOT_FOUND"
        if i[0][0] != "pending":
            return "INVALID_STATE_TRANSITION"
        c.execute("UPDATE invitations SET status='revoked' WHERE id=%s", (inv,))
        return "OK"


class RevokeCode(Op):
    """REVOKE_CODE (v0.3.8 DA-5, auxiliar minima): L(R6,X,codigo) HOLD; active -> revoked (OK); otro estado ->
    INVALID_STATE_TRANSITION; inexistente -> NOT_FOUND."""
    name = "REVOKE_CODE"
    def gate_key(self):
        return "member", self.p["code"]
    def body(self, c):
        code = self.p["code"]
        self.L(c, "R6", "X", "SELECT id FROM class_join_codes WHERE id=%s", (code,))
        yield HOLD
        d = self.RD(c, "SELECT status FROM class_join_codes WHERE id=%s", (code,))
        if not d:
            return "NOT_FOUND"
        if d[0][0] != "active":
            return "INVALID_STATE_TRANSITION"
        c.execute("UPDATE class_join_codes SET status='revoked' WHERE id=%s", (code,))
        return "OK"


class OrgUpdate(Op):
    """ORG_UPDATE (auxiliar, DISENO_v038 §11.2): L(R1,X,org) HOLD; cambia el estado (active/suspended) y/o el modo de C6.
    Sin ningun cambio efectivo -> INVALID_STATE_TRANSITION; inexistente -> NOT_FOUND. No cambia max_students."""
    name = "ORG_UPDATE"
    def gate_key(self):
        return "member", self.p["org"]
    def body(self, c):
        org, status, mode = self.p["org"], self.p.get("status"), self.p.get("mode")
        if status not in (None, "active", "suspended") or mode not in (None, "invite_only", "code_with_approval", "code_auto") \
                or (status is None and mode is None):
            raise ValueError(f"ORG_UPDATE: parametros no validos {status!r}/{mode!r} (error del arnes, no un resultado)")
        self.L(c, "R1", "X", "SELECT id FROM organizations WHERE id=%s", (org,))
        yield HOLD
        o = self.RD(c, "SELECT status, mode FROM organizations WHERE id=%s", (org,))
        if not o:
            return "NOT_FOUND"
        new_status, new_mode = status or o[0][0], mode or o[0][1]
        if (new_status, new_mode) == tuple(o[0]):
            return "INVALID_STATE_TRANSITION"
        c.execute("UPDATE organizations SET status=%s, mode=%s WHERE id=%s", (new_status, new_mode, org))
        return "OK"



class TurnTerminator(Op):
    """Termina (confirma) un turno reservado SIN bloqueos R1-R7 (variante de CON-38): L(R8) L(R9). Modela la confirmacion de F5.
    v0.3.7 (H12): regla de F5 del maestro v0.3 ("turno reserved y vigente; si no, TURN_EXPIRED"), con el instante efectivo
    tomado DESPUES del ultimo bloqueo (como T-1..T-3). Un turno vencido no se confirma: queda reserved hasta que J-expire lo
    marque expired. El turno debe ser de la conversacion indicada (si no, NOT_FOUND).
    v0.3.8 etapa 4d (X5): OK / ALREADY_COMMITTED (I) / TURN_EXPIRED / NOT_FOUND; desaparece NOT_RESERVED."""
    name = "TURN_END"
    def gate_key(self):
        return "conversation", self.p["conversation"]
    def body(self, c):
        conv, turn = self.p["conversation"], self.p["turn"]
        self.L(c, "R8", "X", "SELECT id FROM conversations WHERE id=%s", (conv,))
        self.L(c, "R9", "X", "SELECT id FROM help_turns WHERE id=%s", (turn,))
        yield HOLD
        t = self.clock(c)
        self.t_effective = t
        r = self.RD(c, "SELECT status, conversation_id, expires_at > %s FROM help_turns WHERE id=%s", (t, turn))
        if not r or str(r[0][1]) != str(conv):
            return "NOT_FOUND"
        # v0.3.8 4d (X5): committed -> ALREADY_COMMITTED (I); expired (J-expire gano) o reserved vencido -> TURN_EXPIRED
        if r[0][0] == "committed":
            return "TURN_EXPIRED" if self.p.get("_mut_x5") else "ALREADY_COMMITTED"   # MUT-X5: confunde committed
        if r[0][0] == "expired" or not r[0][2]:
            return "TURN_EXPIRED"
        c.execute("UPDATE help_turns SET status='committed' WHERE id=%s AND status='reserved'", (turn,))
        return "OK"


class ArchiveClass(Op):
    """ARCHIVE: archiva una clase. L(R3,C,titular) L(R4,X,K) HOLD. v0.3.8 etapa 4d (H26): mismo contrato que C3 con la clase
    'active' como estado de partida (TEACHER_INVALID / NOT_FOUND / FORBIDDEN / INVALID_STATE_TRANSITION / OK)."""
    name = "ARCHIVE"
    gate_param = "teacher"
    def body(self, c):
        T, K = self.p["teacher"], self.p["klass"]
        self.L(c, "R3", "C", "SELECT id FROM memberships WHERE id=%s", (T,))
        self.L(c, "R4", "X", "SELECT id FROM classes WHERE id=%s", (K,))
        yield HOLD
        res = _class_owner_check(self, c, T, K, "active")                         # v0.3.8 4d (H26), como C3
        if res == "OK_NOOP":
            return "OK"
        if res:
            return res
        c.execute("UPDATE classes SET status='archived' WHERE id=%s", (K,))
        return "OK"


class Unenroll(Op):
    """Retirar una inscripcion (C8 'retirar'; auxiliar de la mezcla). L(R3,C,S) L(R4,C,K) L(R7,X,E).
    v0.3.7 (H16, H17, D7, contrato de C8 en el maestro v0.3): inscripcion inexistente o que no es de (K, S) -> NOT_FOUND;
    ya retirada -> INVALID_STATE_TRANSITION; nunca OK sin transicion. Como en v0.3.6, active y pending pasan a removed."""
    name = "UNENROLL"
    def body(self, c):
        S, K, E = self.p["student"], self.p["klass"], self.p["enrollment"]
        self.L(c, "R3", "C", "SELECT id FROM memberships WHERE id=%s", (S,))
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        self.L(c, "R7", "X", "SELECT id FROM class_enrollments WHERE id=%s", (E,))
        yield HOLD
        e = self.RD(c, "SELECT status, class_id, student_membership_id FROM class_enrollments WHERE id=%s", (E,))
        if not e or str(e[0][1]) != str(K) or str(e[0][2]) != str(S):
            return "NOT_FOUND"
        if e[0][0] == "removed":
            return "INVALID_STATE_TRANSITION"
        t = self.clock(c)
        self.t_effective = t
        c.execute("UPDATE class_enrollments SET status='removed', removal_reason='manual', removed_at=%s WHERE id=%s", (t, E))
        return "OK"


# ---------------------------------------------------------------- v0.3.8 etapa 4c (docs/ENMIENDA_v038_4c.md)
class AddSeats(Op):
    """ADD_SEATS (E3): L(R4,C,K) L(R4^2,X,K) HOLD; clase inexistente -> NOT_FOUND; clase no activa -> CLASS_INVALID; OK (T)
    inserta un paquete 'active' de `seats` plazas con `expires_at` opcional. seats <= 0 es un error del llamador (ValueError)."""
    name = "ADD_SEATS"
    def __init__(self, **kw):
        super().__init__(**kw)
        if not isinstance(self.p.get("seats"), int) or self.p["seats"] <= 0:
            raise ValueError("ADD_SEATS: seats debe ser un entero > 0")
    def body(self, c):
        K = self.p["klass"]
        self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        self.L_cap(c, K)
        yield HOLD
        k = self.RD(c, "SELECT status FROM classes WHERE id=%s", (K,))
        if not k:
            return "NOT_FOUND"
        if k[0][0] != "active":
            return "CLASS_INVALID"
        self.pack_id = self.p.get("pack_id") or uuid.uuid4()
        c.execute("INSERT INTO class_seat_packs (id, class_id, seats, status, expires_at) VALUES (%s,%s,%s,'active',%s)",
                  (self.pack_id, K, self.p["seats"], self.p.get("expires_at")))
        return "OK"


class CancelSeats(Op):
    """CANCEL_SEATS (E3): la clase del paquete se descubre sin bloqueo (columna inmutable) -> L(R4^2,X,K) HOLD; inexistente ->
    NOT_FOUND; ya cancelado -> INVALID_STATE_TRANSITION; active -> cancelled (OK). Puede dejar la clase POR ENCIMA del limite:
    esta permitido (E2, respuesta 2 de Ignacio); solo se rechazan las altas nuevas."""
    name = "CANCEL_SEATS"
    def body(self, c):
        pk = self.p["pack"]
        k = self.RD(c, "SELECT class_id FROM class_seat_packs WHERE id=%s", (pk,))
        if k:
            self.L_cap(c, k[0][0])
        yield HOLD
        st = self.RD(c, "SELECT status FROM class_seat_packs WHERE id=%s", (pk,))
        if not st:
            return "NOT_FOUND"
        if st[0][0] != "active":
            return "INVALID_STATE_TRANSITION"
        c.execute("UPDATE class_seat_packs SET status='cancelled' WHERE id=%s", (pk,))
        return "OK"


class CancelPending(Op):
    """CANCEL_PENDING (E4, respuesta 1 de Ignacio): el profesor cancela un ingreso pendiente y libera la plaza.
    S, K y el perfil de S se descubren sin bloqueo (columnas inmutables) -> [L(R2,C,perfil)] L(R3,X,S) L(R4,C,K) L(R7,X,E) HOLD.
    E inexistente -> NOT_FOUND; E no pending -> INVALID_STATE_TRANSITION; OK (T): E -> removed ('rejected'); si S esta pending,
    no le queda otra inscripcion pending/active y su perfil esta 'active', S -> removed (sin solicitud huerfana). Con perfil
    'provisioned' S se conserva pending: V13 (T-V13-2) prohibe una membresia viva no pending de un perfil no activo, y esa cuenta
    es una activacion pendiente (B5/B7), no una solicitud por codigo. No consulta la capacidad (Δ -1)."""
    name = "CANCEL_PENDING"
    def body(self, c):
        E = self.p["enrollment"]
        d = self.RD(c, "SELECT e.student_membership_id, e.class_id, m.user_id FROM class_enrollments e "
                       "JOIN memberships m ON m.id = e.student_membership_id WHERE e.id=%s", (E,))
        if d:
            S, K, prof = d[0]
            if prof is not None:
                self.L(c, "R2", "C", "SELECT id FROM profiles WHERE id=%s", (prof,))   # G-V13c: retirar S lee el perfil
            self.L(c, "R3", "X", "SELECT id FROM memberships WHERE id=%s", (S,))
            self.L(c, "R4", "C", "SELECT id FROM classes WHERE id=%s", (K,))
        self.L(c, "R7", "X", "SELECT id FROM class_enrollments WHERE id=%s", (E,))     # por parametro, tambien si no existe (K-1)
        yield HOLD
        if not d:
            return "NOT_FOUND"
        e = self.RD(c, "SELECT status FROM class_enrollments WHERE id=%s", (E,))
        if e[0][0] != "pending":
            return "INVALID_STATE_TRANSITION"
        t = self.clock(c)
        self.t_effective = t
        c.execute("UPDATE class_enrollments SET status='removed', removal_reason='rejected', removed_at=%s WHERE id=%s", (t, E))
        m = self.RD(c, "SELECT status FROM memberships WHERE id=%s", (S,))
        others = self.RD(c, "SELECT 1 FROM class_enrollments WHERE student_membership_id=%s AND id<>%s "
                            "AND status IN ('pending','active') LIMIT 1", (S, E))
        pf = self.RD(c, "SELECT account_status FROM profiles WHERE id=%s", (prof,)) if prof is not None else []
        if (m and m[0][0] == "pending" and not others and pf and pf[0][0] == "active"
                and not self.p.get("_mut_keep_orphan")):
            c.execute("UPDATE memberships SET status='removed' WHERE id=%s", (S,))
            self.membership_change = "removed"
        return "OK"


class B5(Op):
    """B5 (E6): alta de un alumno aprovisionado sin clase. L(R1,C,org) L(R2,X,perfil nuevo) L(R3S,X,ranura estudiante)
    L(R3,X,membresia nueva) HOLD. Perfil ya existente -> VALIDATION_FAILED; organizacion no activa -> ORG_UNAVAILABLE;
    OK (T): perfil 'provisioned' + membresia 'pending'. No ocupa plaza (la plaza la ocupa la inscripcion, ENMIENDA E2)."""
    name = "B5"
    def body(self, c):
        org, prof, mid = self.p["org"], self.p["profile"], self.p["new_id"]
        self.L(c, "R1", "C", "SELECT id FROM organizations WHERE id=%s", (org,))
        self.L_ids(c, "R2", "X", "profiles", [prof])
        self.L_slot(c, org, prof, "student")
        self.L_ids(c, "R3", "X", "memberships", [mid])
        yield HOLD
        if self.RD(c, "SELECT 1 FROM profiles WHERE id=%s", (prof,)):
            self.reason = "profile_exists"; return "VALIDATION_FAILED"
        o = self.RD(c, "SELECT status FROM organizations WHERE id=%s", (org,))
        if not o or o[0][0] != "active":
            return "ORG_UNAVAILABLE"
        c.execute("INSERT INTO profiles VALUES (%s,'provisioned')", (prof,))
        c.execute("INSERT INTO memberships (id, organization_id, user_id, role, status) VALUES (%s,%s,%s,'student','pending')",
                  (mid, org, prof))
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
