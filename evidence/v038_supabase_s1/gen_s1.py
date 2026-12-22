# Genera supabase_s1/10_casos_s1.sql (llamadas a pocg_t.run_case). Ver 02_helper_pruebas.sql.
import sys
RUN = sys.argv[1] if len(sys.argv) > 1 else 's1-1'
U = lambda n: f"a0000000-0000-0000-0000-{n:012d}"
O, PA, PP, PT, P3 = U(1), U(11), U(12), U(13), U(14)
T, MA, MP, M3, C, E1 = U(21), U(22), U(23), U(24), U(31), U(41)
q = lambda s: "'" + s.replace("'", "''") + "'"
K = lambda r, s, u: f"pocg_akey({r},{s},'{u}')"
C_I = "SET CONSTRAINTS ALL IMMEDIATE"
L = []
def case(cid, desc, role, guard, stmts, exp, txt=''):
    arr = "ARRAY[" + ",".join(q(s) for s in stmts) + "]"
    L.append(f"SELECT pocg_t.run_case({q(RUN)},{q(cid)},{q(desc)},{q(role)},{'true' if guard else 'false'},{arr},{q(exp)},{q(txt)});")
ins_e = lambda i, m, st: f"INSERT INTO class_enrollments(id,class_id,student_membership_id,status) VALUES ('{i}','{C}','{m}','{st}')"
case('V13-1','membresia pending de perfil provisioned -> active (sin guardia)','pocg_app',False,
     [f"UPDATE memberships SET status='active' WHERE id='{MP}'"],'23514','v13_provisioned_profile')
case('V13-2','perfil active -> provisioned','pocg_app',False,
     [f"UPDATE profiles SET account_status='provisioned' WHERE id='{PA}'"],'23514','v13_profile_no_return_to_provisioned')
case('V13-3','alta de membresia active de perfil provisioned','pocg_app',False,
     [f"INSERT INTO memberships(id,organization_id,user_id,role,status) VALUES ('{U(25)}','{O}','{PP}','teacher','active')"],'23514','v13_provisioned_profile')
case('V13-4','control: alta de membresia pending de perfil provisioned (permitido)','pocg_app',False,
     [f"INSERT INTO memberships(id,organization_id,user_id,role,status) VALUES ('{U(26)}','{O}','{PP}','teacher','pending')"],'OK')
case('V14-1','inscripcion active de membresia pending (al confirmar)','pocg_app',False,
     [ins_e(U(42),MP,'active'), C_I],'23514','v14_enrollment_membership')
case('V14-2','membresia con inscripcion active -> removed (al confirmar)','pocg_app',False,
     [f"UPDATE memberships SET status='removed' WHERE id='{MA}'", C_I],'23514','v14_membership_enrollments')
case('V14-3','control: inscripcion pending de membresia pending (permitido)','pocg_app',False,
     [ins_e(U(43),MP,'pending'), C_I],'OK')
case('V14-4','control diferido: membresia removed y despues su inscripcion removed, misma tx (permitido)','pocg_app',False,
     [f"UPDATE memberships SET status='removed' WHERE id='{MA}'", f"UPDATE class_enrollments SET status='removed' WHERE id='{E1}'", C_I],'OK')
case('G-1','guardia: inscripcion sin bloqueos','pocg_app',True,[ins_e(U(44),M3,'pending')],'PX001','R3 C/X estudiante')
case('G-2','guardia: inscripcion con R3 C y R4 C pero sin R4^2 X','pocg_app',True,
     [f"SELECT pocg_alock(ARRAY[{K(3,1,M3)},{K(4,1,C)}], true)", ins_e(U(44),M3,'pending')],'PX001','R4^2 X capacidad')
case('G-3','guardia: inscripcion con todos los bloqueos (permitido)','pocg_app',True,
     [f"SELECT pocg_alock(ARRAY[{K(3,1,M3)},{K(4,1,C)}], true)", f"SELECT pocg_alock(ARRAY[{K(4,2,C)}], false)", ins_e(U(44),M3,'pending')],'OK')
case('G-4','guardia: cambiar seat_base aun con R4 X y R3 titular','pocg_app',True,
     [f"SELECT pocg_alock(ARRAY[{K(3,1,T)}], true)", f"SELECT pocg_alock(ARRAY[{K(4,1,C)}], false)", f"UPDATE classes SET seat_base=30 WHERE id='{C}'"],'PX001','seat_base inmutable')
case('G-5','guardia (fixture): DELETE','pocg_fixture',True,[f"DELETE FROM class_enrollments WHERE id='{E1}'"],'PX001','DELETE no previsto')
case('G-6','guardia (fixture): TRUNCATE','pocg_fixture',True,["TRUNCATE help_turns"],'PX001','TRUNCATE')
case('G-7','guardia: alta de membresia sin ranura (org, usuario, rol)','pocg_app',True,
     [f"SELECT pocg_alock(ARRAY[{K(1,1,O)},{K(2,1,P3)}], true)", f"SELECT pocg_alock(ARRAY[{K(3,1,U(27))}], false)",
      f"INSERT INTO memberships(id,organization_id,user_id,role,status) VALUES ('{U(27)}','{O}','{P3}','teacher','active')"],'PX001','R3 X ranura')
case('G-8','guardia: alta de membresia con todos los bloqueos (permitido)','pocg_app',True,
     [f"SELECT pocg_alock(ARRAY[{K(1,1,O)},{K(2,1,P3)}], true)", f"SELECT pocg_alock(ARRAY[pocg_akey_slot('{O}','{P3}','teacher'),{K(3,1,U(27))}], false)",
      f"INSERT INTO memberships(id,organization_id,user_id,role,status) VALUES ('{U(27)}','{O}','{P3}','teacher','active')"],'OK')
case('G-9','guardia: escritura sin regla (INSERT en assignments)','pocg_app',True,
     [f"INSERT INTO assignments(id,class_id,status) VALUES ('{U(51)}','{C}','draft')"],'PX001','sin regla')
case('G-10','guardia: ranura con el ROL equivocado (R-1)','pocg_app',True,
     [f"SELECT pocg_alock(ARRAY[{K(1,1,O)},{K(2,1,P3)}], true)", f"SELECT pocg_alock(ARRAY[pocg_akey_slot('{O}','{P3}','student'),{K(3,1,U(27))}], false)",
      f"INSERT INTO memberships(id,organization_id,user_id,role,status) VALUES ('{U(27)}','{O}','{P3}','teacher','active')"],'PX001','R3 X ranura')
case('P-1','app: DELETE','pocg_app',False,[f"DELETE FROM class_enrollments WHERE id='{E1}'"],'42501')
case('P-2','app: TRUNCATE','pocg_app',False,["TRUNCATE help_turns"],'42501')
case('P-3','app: CREATE TABLE en el esquema','pocg_app',False,["CREATE TABLE pocg_s1.x_intruso(i int)"],'42501')
case('P-4','app: ALTER TABLE DISABLE TRIGGER','pocg_app',False,["ALTER TABLE class_enrollments DISABLE TRIGGER pocg_a_v14_enrollment"],'42501')
case('P-5','inject: DELETE','pocg_inject',False,[f"DELETE FROM class_enrollments WHERE id='{E1}'"],'42501')
case('P-6','inject: INSERT en classes (no concedido)','pocg_inject',False,
     [f"INSERT INTO classes(id,organization_id,teacher_membership_id,status) VALUES ('{U(32)}','{O}','{T}','active')"],'42501')
case('P-7','observer: UPDATE','pocg_observer',False,[f"UPDATE organizations SET status='suspended' WHERE id='{O}'"],'42501')
case('P-8','fixture: session_replication_role = replica','pocg_fixture',False,["SET LOCAL session_replication_role = replica"],'42501')
case('P-9','inject: session_replication_role = replica (local si; en Supabase no)','pocg_inject',False,["SET LOCAL session_replication_role = replica"],'42501')
case('P-10','observer: lectura (permitido)','pocg_observer',False,["SELECT count(*) FROM class_enrollments"],'OK')
case('P-11','app: lectura y escritura permitida (UPDATE organizations, sin guardia)','pocg_app',False,
     [f"UPDATE organizations SET mode='code_auto' WHERE id='{O}'"],'OK')
case('I-1','inyeccion alternativa: pocg_owner desactiva T-V14-1, corrompe, reactiva; la corrupcion queda visible','pocg_owner',False,
     ["ALTER TABLE class_enrollments DISABLE TRIGGER pocg_a_v14_enrollment", ins_e(U(45),MP,'active'),
      "ALTER TABLE class_enrollments ENABLE TRIGGER pocg_a_v14_enrollment", C_I,
      "SELECT pocg_t.fail('corrupcion no visible') WHERE NOT EXISTS (SELECT 1 FROM class_enrollments e JOIN memberships m ON m.id=e.student_membership_id WHERE e.status='active' AND m.status='pending')"],'OK')
case('I-2','tras I-1 el disparador sigue activo y rechaza','pocg_app',False,[ins_e(U(46),MP,'active'), C_I],'23514','v14_enrollment_membership')
case('I-3','inyeccion de V13 con pocg_owner (desactiva T-V13-2)','pocg_owner',False,
     ["ALTER TABLE memberships DISABLE TRIGGER pocg_a_v13_membership", f"UPDATE memberships SET status='active' WHERE id='{MP}'", C_I,
      "ALTER TABLE memberships ENABLE TRIGGER pocg_a_v13_membership",
      f"SELECT pocg_t.fail('V13 no inyectada') WHERE NOT EXISTS (SELECT 1 FROM memberships WHERE id='{MP}' AND status='active')"],'OK')

fx = [f"INSERT INTO organizations VALUES ('{O}','active','invite_only')",
      f"INSERT INTO profiles VALUES ('{PA}','active'),('{PP}','provisioned'),('{PT}','active'),('{P3}','active')",
      f"INSERT INTO memberships(id,organization_id,user_id,role,status) VALUES ('{T}','{O}','{PT}','teacher','active'),('{MA}','{O}','{PA}','student','active'),('{MP}','{O}','{PP}','student','pending'),('{M3}','{O}','{P3}','student','active')",
      f"INSERT INTO classes(id,organization_id,teacher_membership_id,status,seat_base) VALUES ('{C}','{O}','{T}','active',5)",
      ins_e(E1,MA,'active')]
clean = "DELETE FROM class_enrollments; DELETE FROM class_seat_packs; DELETE FROM assignments; DELETE FROM classes; DELETE FROM memberships; DELETE FROM profiles; DELETE FROM organizations;"
out = [f"-- S1 Supabase, corrida {RUN}. Generado por work/gen_s1.py.",
       "SET search_path = pocg_s1; SET ROLE pocg_fixture;", *[s + ";" for s in fx], "SET CONSTRAINTS ALL IMMEDIATE; SET CONSTRAINTS ALL DEFERRED;  -- el conector ejecuta todo en UNA transaccion: vaciar eventos diferidos del fixture", "RESET ROLE;",
       *L,
       "SET search_path = pocg_s1; SET ROLE pocg_fixture;", clean, "RESET ROLE;",
       f"SELECT id, esperado, obtenido, ok, left(mensaje,100) AS mensaje FROM pocg_t.s1_res WHERE run={q(RUN)} ORDER BY n;"]
open('/home/claude/pocg/supabase_s1/10_casos_s1.sql','w').write("\n".join(out)+"\n")
print(len(L), "casos")
