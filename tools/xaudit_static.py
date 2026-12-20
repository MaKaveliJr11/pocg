"""Auditoria cruzada ESTATICA matriz <-> codigo real (no usa la base de datos; no modifica el arnes).
1. Para cada operacion de pocg/ops.py: secuencia real de pasos L(rango, modo, tabla) leida del codigo fuente (AST) frente a
   coverage.SPEC (matriz de C.5): bloqueos de la matriz que el codigo no toma y bloqueos del codigo que la matriz no contempla.
2. Consistencia tabla <-> rango (espacio de nombres del bloqueo de aviso): una misma tabla siempre con el mismo rango.
3. Scripts de carga de pgbench (generados por starvation.py para `advisory`) frente a SPEC de F1/F7.
4. Inventario de TODAS las escrituras (INSERT/UPDATE/DELETE) de pocg/, sql/ y scripts de carga sobre tablas P1/P2,
   clasificadas por ruta; cualquier escritura sin clasificar es una discrepancia.
Salida: JSON en stdout (y tools/out/xaudit_static.json)."""
import ast, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from pocg import coverage, ops as OPS   # solo lectura: SPEC y clases

TABLE_RANK = {t: f"R{r}" for t, (r, sub) in OPS.TABLE_NS.items()}    # v0.3.6: (rango, subespacio) en ops.TABLE_NS
P1P2_TABLES = set(TABLE_RANK)


def op_lock_sequences():
    src = open(os.path.join(ROOT, "pocg", "ops.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    out = {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and any(getattr(b, "id", None) == "Op" for b in node.bases):
            name = next((st.value.value for st in node.body if isinstance(st, ast.Assign)
                         and getattr(st.targets[0], "id", None) == "name"), node.name)
            seq = []
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "L" and len(sub.args) >= 4:
                    rank, mode = sub.args[1].value, sub.args[2].value
                    sql = sub.args[3].value if isinstance(sub.args[3], ast.Constant) else ast.unparse(sub.args[3])
                    m = re.search(r"FROM\s+(\w+)", sql)
                    seq.append(dict(rank=rank, mode=mode, table=m.group(1) if m else None, line=sub.lineno, sql=sql))
                elif isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "L_ids":
                    seq.append(dict(rank=sub.args[1].value, mode=sub.args[2].value, table=sub.args[3].value, line=sub.lineno, sql="L_ids"))
                elif isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "L_slot":
                    seq.append(dict(rank="R3S", mode="X", table="ranura(organizacion,usuario)", line=sub.lineno, sql="L_slot"))
                elif isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "L_cap":   # v0.3.8 4c
                    seq.append(dict(rank="R4K", mode="X", table="capacidad(clase)", line=sub.lineno, sql="L_cap"))
                elif isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "L_enr":   # v0.3.7
                    seq.append(dict(rank="R7", mode="X", table="class_enrollments", line=sub.lineno, sql="L_enr"))
            seq.sort(key=lambda d: d["line"])
            out[name] = seq
    return out


def compare_ops(seqs):
    rows, disc = [], []
    spec_by_opname = {}
    for k, cls in coverage.OP_CLASS.items():
        spec_by_opname.setdefault(cls.name, []).append(k)
    for opname, seq in seqs.items():
        keys = spec_by_opname.get(opname)
        if not keys:
            disc.append(f"{opname}: sin entrada en la matriz"); continue
        if opname == "E8a":   # dos ramas: estudiante [R3,R4,R6,R7] y profesor [R3,R6]; el codigo las escribe en ese orden
            exp = [(r, m) for r, m, _ in coverage.SPEC["E8a_student"]] + [(r, m) for r, m, _ in coverage.SPEC["E8a_teacher"][1:]]
        elif opname == "M1":  # M1 sin clase es prefijo de M1_class_re (R4 C y R7 X solo si hay clase)
            exp = [(r, m) for r, m, _ in coverage.SPEC["M1_class_re"]]
        elif any(k.endswith("_re") for k in keys):   # v0.3.7: la ruta de alta es prefijo de la de reactivacion (+R7 X por L_enr)
            exp = [(r, m) for r, m, _ in coverage.SPEC[next(k for k in keys if k.endswith("_re"))]]
        else:
            exp = [(r, m) for r, m, _ in coverage.SPEC[keys[0]]]
        got = [(d["rank"], d["mode"]) for d in seq]
        missing = [e for e in exp if e not in got]
        extra = [g for g in got if g not in exp]
        order_ok = got == exp
        tbl_bad = [f"{d['rank']} sobre {d['table']} (la tabla corresponde a {TABLE_RANK.get(d['table'])})"
                   for d in seq if d["rank"] not in ("R3S", "R4K") and TABLE_RANK.get(d["table"]) != d["rank"]]
        rows.append(dict(op=opname, matrix=exp, code=got, missing_in_code=missing, not_in_matrix=extra, same_order=order_ok,
                         table_rank_mismatch=tbl_bad, lines=[d["line"] for d in seq]))
        for x in missing: disc.append(f"{opname}: la matriz exige {x} y el codigo no lo toma")
        for x in extra: disc.append(f"{opname}: el codigo toma {x} y la matriz no lo contempla")
        if not order_ok and not missing and not extra: disc.append(f"{opname}: mismo conjunto, distinto orden {got} vs {exp}")
        for x in tbl_bad: disc.append(f"{opname}: {x}")
    return rows, disc


def pgbench_scripts():
    """Genera (sin BD) los scripts de carga para advisory y extrae sus pasos de bloqueo."""
    from pocg import starvation
    OPS.set_mech("advisory")
    res = {}
    for name, script in (("F1_estatico", starvation._f1_script("o", "s", "k", "t", "e")),
                         ("F1_dinamico", starvation._f1_script("o", dynamic=True, W=8)),
                         ("F7_estatico", starvation._poll_script("o", "s", "k")),
                         ("F7_dinamico", starvation._poll_script("o", dynamic=True, W=8))):
        steps = []
        for line in script.splitlines():
            m = re.match(r"SELECT pg_advisory_xact_lock(_shared)?\(pocg_akey\((\d+), (\d+),", line)
            if m: steps.append((f"R{m.group(2)}", "C" if m.group(1) else "X"))
            if re.match(r"SELECT pg_advisory_xact_lock(_shared)?\((\d+),", line):
                steps.append(("FORMA_INT4x2", line.strip()[:60]))      # forma de 32 bits: no debe aparecer
            if "FOR SHARE" in line or "FOR UPDATE" in line: steps.append(("FILA", line.strip()[:60]))
            if "FOR NO KEY UPDATE" in line: steps.append(("FILA_X", line.strip()[:60]))
        res[name] = dict(steps=steps, script=script)
    OPS.set_mech("rows")
    exp_f1 = [(r, m) for r, m, _ in coverage.SPEC["F1"]]
    exp_f7 = [(r, m) for r, m, _ in coverage.SPEC["F7"]]
    disc = []
    for name, d in res.items():
        adv = [s for s in d["steps"] if s[0].startswith("R")]
        exp = exp_f1 if name.startswith("F1") else exp_f7
        d["advisory_steps"] = adv; d["expected"] = exp; d["match"] = adv == exp
        rowlocks = [s for s in d["steps"] if s[0] == "FILA"]
        if rowlocks: disc.append(f"pgbench {name}: toma bloqueos de fila compartidos {rowlocks}")
        old = [s for s in d["steps"] if s[0] == "FORMA_INT4x2"]
        if old: disc.append(f"pgbench {name}: usa la forma de clave de 32 bits {old}")
        if adv != exp: disc.append(f"pgbench {name}: pasos {adv} != matriz {exp}")
    return res, disc


WRITE_RE = re.compile(r"\b(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+(\w+)", re.I)
# clasificacion explicita de cada ruta de escritura conocida: (archivo, funcion o clase) -> categoria
CLASSIFY = [
    (("pocg/ops.py", None), "OPERACION (Op): cubierta por la matriz, la auditoria pg_locks y la guardia PX001"),
    (("pocg/ops.py", "J_EXPIRE_SQL"), "J-expire: excepcion justificada (solo reserved vencido -> expired; RESOLUCION_v035 §1.3)"),
    (("pocg/fixtures.py", None), "ARNES: datos de prueba de C.4 (antes de cada iteracion, conexion sin guardia)"),
    (("pocg/scenarios.py", None), "ARNES: datos de prueba por escenario"),
    (("pocg/coverage.py", None), "ARNES: datos de prueba de la auditoria / colisiones"),
    (("pocg/int19.py", None), "ARNES: corrupciones deliberadas de INT-19 y datos validos"),
    (("pocg/mix.py", "World"), "ARNES: mundo inicial de la mezcla"),
    (("pocg/mix.py", "_one_op"), "MEZCLA auxiliar por la conexion SIN guardia (fx): perfiles, invitaciones y la cuenta aprovisionada de B5 (no modelada) previas a B3/B7/M1; no crean P1/P2"),
    (("pocg/temporal.py", None), "ARNES: datos de las pruebas T-* (conexion sin guardia)"),
    (("pocg/integrity.py", None), "ARNES: datos de los casos V-I (conexion sin guardia, antes de cada caso)"),
    (("pocg/starvation.py", "_f1_script"), "CARGA pgbench: F1 con la misma secuencia de bloqueos (comprobada aparte)"),
    (("pocg/starvation.py", None), "ARNES: preparacion de la inanicion (clases/inscripciones de prueba, cur_target)"),
    (("pocg/behaviors.py", None), "ARNES: pruebas de C.1 y J-* (semantica de PostgreSQL; guardia desactivada con SET LOCAL donde procede)"),
    (("pocg/cost.py", None), "ARNES: preparacion de la medicion de coste"),
    (("pocg/det.py", None), "ARNES: preparacion de iteraciones"),
    (("pocg/harness.py", None), "ARNES: TRUNCATE/limpieza"),
    # v0.3.8: pruebas de permanencia y controles (conexiones propias de pocg_app/pocg_fixture/pocg_inject; escriben a proposito,
    # con o sin guardia, para comprobar que los disparadores permanentes y la guardia rechazan). Clasificadas en la etapa 4c.
    (("pocg/int_v13perm.py", None), "PRUEBA: INT-V13-perm (escrituras deliberadas contra T-V13 y la separacion de roles)"),
    (("pocg/int_v13perm_controls.py", None), "PRUEBA: controles negativos de INT-V13-perm"),
    (("pocg/int_v14perm.py", None), "PRUEBA: INT-V14-perm (escrituras deliberadas contra T-V14; carreras sin coordinar)"),
    (("pocg/v038_stage3.py", None), "PRUEBA: controles de la etapa 3 (W sin guardia, R-B7-UNGUARDED)"),
    (("pocg/v038_stage4b.py", None), "PRUEBA: controles de la etapa 4b"),
    (("pocg/v038_stage4c.py", None), "PRUEBA: controles de la etapa 4c (guardia de seat_base y paquetes)"),
    (("pocg/install.py", None), "INSTALADOR / inyeccion explicita (pocg_inject, DR6-3b)"),
    (("sql/v13_permanent.sql", None), "RESTRICCION PERMANENTE (no escribe tablas)"),
    (("sql/v14_permanent.sql", None), "RESTRICCION PERMANENTE (no escribe tablas)"),
    (("sql/schema.sql", None), "ESQUEMA"),
    (("sql/guard_advisory.sql", None), "GUARDIA (no escribe tablas; texto de reglas)"),
]


def _enclosing(tree):
    spans = []
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.Assign)) and hasattr(n, "end_lineno"):
            nm = n.name if hasattr(n, "name") else (getattr(n.targets[0], "id", None) if isinstance(n, ast.Assign) else None)
            if nm: spans.append((n.lineno, n.end_lineno, nm, type(n).__name__))
    return spans


def write_inventory():
    inv, disc = [], []
    for d in ("pocg", "sql"):
        for fn in sorted(os.listdir(os.path.join(ROOT, d))):
            p = os.path.join(ROOT, d, fn); rel = f"{d}/{fn}"
            if not fn.endswith((".py", ".sql")): continue
            text = open(p, encoding="utf-8").read()
            spans = _enclosing(ast.parse(text)) if fn.endswith(".py") else []
            for i, line in enumerate(text.splitlines(), 1):
                for m in WRITE_RE.finditer(line):
                    tbl = m.group(2).lower()
                    if tbl not in P1P2_TABLES: continue
                    if rel == "sql/guard_advisory.sql": continue
                    if fn.endswith(".py") and not re.search(r"[\"']", line): continue   # solo SQL en literales
                    encl = [s for s in spans if s[0] <= i <= s[1]]
                    names = [s[2] for s in sorted(encl, key=lambda s: s[1] - s[0])]
                    cat = None
                    for (f, fun), c in CLASSIFY:
                        if f == rel and (fun is None or fun in names):
                            if cat is None or fun is not None: cat = c
                    if rel == "pocg/ops.py":
                        opcls = next((n for n in names if n in {c.__name__ for c in vars(OPS).values() if isinstance(c, type)}), None)
                        if "J_EXPIRE_SQL" in names or "j_expire_batch" in names: cat = CLASSIFY[1][1]
                        elif opcls is None: cat = None
                    inv.append(dict(file=rel, line=i, op=m.group(1).upper().split()[0], table=tbl, enclosing=names[:3], category=cat))
                    if cat is None: disc.append(f"escritura NO CLASIFICADA {rel}:{i} {m.group(1)} {tbl} en {names[:2]}")
    return inv, disc


def main():
    seqs = op_lock_sequences()
    rows, d1 = compare_ops(seqs)
    pg, d2 = pgbench_scripts()
    inv, d3 = write_inventory()
    # consistencia global tabla <-> rango en el codigo
    t2r = {}
    for op, seq in seqs.items():
        for s in seq: t2r.setdefault(s["table"], set()).add(s["rank"])
    d4 = [f"tabla {t} bloqueada con rangos distintos {sorted(r)}" for t, r in t2r.items() if len(r) > 1]
    shared_ns = {r: sorted(t for t, rr in TABLE_RANK.items() if rr == r) for r in set(TABLE_RANK.values())}
    shared_ns = {r: ts for r, ts in shared_ns.items() if len(ts) > 1}
    out = dict(ops=rows, pgbench={k: {kk: v for kk, v in d.items() if kk != "script"} for k, d in pg.items()},
               table_rank_in_code={t: sorted(r) for t, r in t2r.items()}, namespaces_shared_by_several_tables=shared_ns,
               writes=inv, writes_by_category={}, discrepancies=d1 + d2 + d3 + d4)
    for w in inv:
        out["writes_by_category"].setdefault(w["category"] or "NO CLASIFICADA", 0)
        out["writes_by_category"][w["category"] or "NO CLASIFICADA"] += 1
    os.makedirs(os.path.join(ROOT, "tools", "out"), exist_ok=True)
    json.dump(out, open(os.path.join(ROOT, "tools", "out", "xaudit_static.json"), "w"), indent=1, ensure_ascii=False, default=str)
    print(json.dumps({k: out[k] for k in ("discrepancies", "writes_by_category", "namespaces_shared_by_several_tables", "table_rank_in_code")}, indent=1, ensure_ascii=False))
    for r in rows:
        print(r["op"], "orden_igual=", r["same_order"], "falta=", r["missing_in_code"], "extra=", r["not_in_matrix"], r["table_rank_mismatch"])
    for k, d in pg.items(): print("pgbench", k, d["match"], d["advisory_steps"])


if __name__ == "__main__":
    main()
