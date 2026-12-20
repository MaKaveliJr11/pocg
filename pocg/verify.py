"""Consultas de verificacion V1-V6 (C.7). SQL de prueba, no de produccion.
Se ejecutan en una conexion aparte, en READ COMMITTED, tras terminar las transacciones.
Con `org` se acotan a la organizacion de la iteracion (las tablas contienen filas de otras iteraciones);
sin `org` se ejecutan tal como estan en C.7 (globales)."""

# V3 tras O-1 (aprobado 2026-12-16): ignora los turnos 'reserved' ya vencidos en el instante de anonimizar.
# Predicado de vigencia = el de P2 en E8a (h.expires_at > now()), evaluado en ese instante: E8a escribe
# anonymized_at = now() en la misma transaccion, asi que "vigente para P2" == "h.expires_at > m.anonymized_at".
# V1, V2, V4 y V6 no cambian.
_Q = {
 "V1": ("SELECT m.id, e.id FROM memberships m JOIN class_enrollments e ON e.student_membership_id = m.id "
        "WHERE m.anonymized_at IS NOT NULL AND e.status <> 'removed'{w}"),
 "V2": ("SELECT m.id, c.id FROM memberships m JOIN classes c ON c.teacher_membership_id = m.id "
        "WHERE m.anonymized_at IS NOT NULL AND c.status = 'active'{w}"),
 "V3": ("SELECT m.id, h.id FROM memberships m JOIN conversations v ON v.student_membership_id = m.id "
        "JOIN help_turns h ON h.conversation_id = v.id "
        "WHERE m.anonymized_at IS NOT NULL AND h.status = 'reserved' AND h.expires_at > m.anonymized_at{w}"),
 "V4": ("SELECT m.id FROM memberships m WHERE m.anonymized_at IS NOT NULL AND m.status <> 'removed'{w}"),
 "V6": ("SELECT v.assignment_id, v.student_membership_id, count(*) FROM conversations v "
        "JOIN memberships m ON m.id = v.student_membership_id{w2} "
        "GROUP BY 1, 2 HAVING count(*) > 1"),
 # V7 (v0.3.6, K-2): como mucho UNA membresia viva (sin anonimizar) por (organizacion, usuario).
 "V7": ("SELECT m.organization_id, m.user_id, count(*) FROM memberships m "
        "WHERE m.anonymized_at IS NULL AND m.user_id IS NOT NULL{w} GROUP BY 1, 2, m.role HAVING count(*) > 1"),   # R-1: por rol
 # V8 (v0.3.7, H7-H11): ninguna inscripcion mezcla organizaciones ni es de una membresia que no sea de estudiante.
 "V8": ("SELECT e.id FROM class_enrollments e JOIN memberships m ON m.id = e.student_membership_id "
        "JOIN classes k ON k.id = e.class_id WHERE (k.organization_id <> m.organization_id OR m.role <> 'student'){w}"),
 # V9 (v0.3.7, H18): ninguna conversacion mezcla la organizacion del estudiante con la de la clase de la actividad.
 "V9": ("SELECT v.id FROM conversations v JOIN memberships m ON m.id = v.student_membership_id "
        "JOIN assignments a ON a.id = v.assignment_id JOIN classes k ON k.id = a.class_id "
        "WHERE k.organization_id <> m.organization_id{w}"),

 # V12 (v0.3.8 DA-4, DISENO_v038 §8): ningun codigo con limite supera sus usos.
 "V12": ("SELECT d.id FROM class_join_codes d JOIN classes k ON k.id = d.class_id "
         "WHERE d.max_uses IS NOT NULL AND d.use_count > d.max_uses{wk}"),
 # V10 (v0.3.8 etapa 4d, H25): el titular de una clase es una membresia de PROFESOR de la MISMA organizacion que la clase.
 "V10": ("SELECT k.id, m.id FROM classes k JOIN memberships m ON m.id = k.teacher_membership_id "
         "WHERE (m.organization_id <> k.organization_id OR m.role <> 'teacher'){wk}"),
 # V11 (v0.3.8 etapa 4c, ENMIENDA E2): capacidad por clase. Comprobable en cualquier estado, tambien por encima del limite:
 # recuento (pending + active) <= seat_base + plazas de TODOS los paquetes de la clase (cualquier estado). Bajar el limite
 # (paquete vencido o cancelado) puede dejar recuento > limite efectivo, y eso esta permitido; nunca puede superar esta cota.
 "V11": ("SELECT k.id FROM classes k WHERE k.seat_base IS NOT NULL{wk} AND "
         "(SELECT count(*) FROM class_enrollments e WHERE e.class_id = k.id AND e.status IN ('pending','active')) > "
         "k.seat_base + (SELECT coalesce(sum(p.seats), 0) FROM class_seat_packs p WHERE p.class_id = k.id)"),
 # V13 (v0.3.8, DISENO_v038 §1): un perfil que no esta 'active' (provisioned o inexistente) no tiene membresias vivas que no
 # esten 'pending'. Es la consulta V13-AUDIT (§16). Las membresias con user_id nulo quedan fuera (L-NULL, DR7-2).
 "V13": ("SELECT m.id, m.user_id FROM memberships m LEFT JOIN profiles p ON p.id = m.user_id "
         "WHERE m.user_id IS NOT NULL AND m.anonymized_at IS NULL AND m.status <> 'pending' "
         "AND (p.id IS NULL OR p.account_status <> 'active'){w}"),
 # V14 (v0.3.8): coherencia membresia/inscripcion. Membresia 'pending' sin inscripciones 'active'; membresia 'removed' sin
 # inscripciones 'pending' ni 'active' (una 'suspended' puede conservarlas: DA-6).
 "V14": ("SELECT m.id, e.id FROM memberships m JOIN class_enrollments e ON e.student_membership_id = m.id "
         "WHERE ((m.status = 'pending' AND e.status = 'active') "
         "OR (m.status = 'removed' AND e.status IN ('pending','active'))){w}"),
}


def run_v(conn, org=None):
    """Devuelve {'V1': [...filas], ...}. Todas deben ser listas vacias."""
    out = {}
    for k, q in _Q.items():
        if org is None:
            out[k] = conn.execute(q.format(w="", w2="", wk="")).fetchall()
        else:
            if k in ("V12", "V11", "V10"):
                out[k] = conn.execute(q.format(wk=" AND k.organization_id=%s"), (org,)).fetchall()
            elif k in ("V6",):
                out[k] = conn.execute(q.format(w="", w2=" AND m.organization_id=%s"), (org,)).fetchall()
            else:
                out[k] = conn.execute(q.format(w=" AND m.organization_id=%s"), (org,)).fetchall()
    return out


def v_clean(v):
    return all(len(rows) == 0 for rows in v.values())


def v_summary(v):
    return {k: len(rows) for k, rows in v.items()}


def check_v5(result, conn, member, reason_checks=None):
    """V5 (lo comprueba el arnes): ANONYMIZED => anonymized_at no nulo y V1-V3 vacias (el llamador las
    ejecuta); DEFERRED => anonymized_at nulo y existe la relacion que motivo el aplazamiento."""
    errs = []
    if result is None:
        return ["V5: E8a sin resultado"]
    anon = conn.execute("SELECT anonymized_at IS NOT NULL, status FROM memberships WHERE id=%s", (member,)).fetchone()
    if result == "ANONYMIZED":
        if not anon[0]:
            errs.append("V5: ANONYMIZED pero anonymized_at nulo")
        if anon[1] != "removed":
            errs.append("V5: ANONYMIZED pero status != removed")
    elif result.startswith("DEFERRED("):
        reason = result[len("DEFERRED("):-1]
        if anon[0]:
            errs.append("V5: DEFERRED pero anonymized_at no nulo")
        q = {
          "active_enrollment": "SELECT count(*) FROM class_enrollments e JOIN classes k ON k.id=e.class_id WHERE e.student_membership_id=%s AND e.status IN ('active','pending') AND k.status='active'",
          "pending_enrollment": "SELECT count(*) FROM class_enrollments e JOIN classes k ON k.id=e.class_id WHERE e.student_membership_id=%s AND e.status IN ('active','pending') AND k.status='active'",
          "in_flight_turn": "SELECT count(*) FROM help_turns h JOIN conversations v ON v.id=h.conversation_id WHERE v.student_membership_id=%s AND h.status='reserved' AND h.expires_at > now()",
          "active_class": "SELECT count(*) FROM classes WHERE teacher_membership_id=%s AND status='active'",
        }.get(reason)
        if q is None:
            if reason != "not_authorized":
                errs.append(f"V5: motivo desconocido {reason}")
        elif conn.execute(q, (member,)).fetchone()[0] == 0:
            # La relacion se comprueba al final: pending puede haber pasado a active (C8) y ambas cuentan;
            # un turno puede haber terminado despues, por eso in_flight_turn no se exige.
            if reason != "in_flight_turn":
                errs.append(f"V5: DEFERRED({reason}) pero la relacion no existe")
    return errs


def v3_split(conn):
    """Diagnostico: turnos 'reserved' de miembros anonimizados, separados en VIGENTES al anonimizar
    (expires_at > anonymized_at: es V3 tras O-1, defecto real) y VENCIDOS al anonimizar (no son violacion tras O-1:
    el turno solo conserva el estado 'reserved' hasta que J-expire lo marca 'expired').
    La suma es el V3 anterior a O-1 (predicado sin vigencia), que se conserva solo como dato."""
    r = conn.execute(
        "SELECT count(*) FILTER (WHERE h.expires_at > m.anonymized_at), "
        "       count(*) FILTER (WHERE h.expires_at <= m.anonymized_at) "
        "FROM memberships m JOIN conversations v ON v.student_membership_id = m.id "
        "JOIN help_turns h ON h.conversation_id = v.id "
        "WHERE m.anonymized_at IS NOT NULL AND h.status = 'reserved'").fetchone()  # sin vigencia a proposito: diagnostico
    return {"V3_vigente_al_anonimizar": r[0], "V3_vencido_al_anonimizar_O1": r[1]}
