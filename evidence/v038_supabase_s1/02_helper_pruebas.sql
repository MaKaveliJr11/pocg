-- Solo pruebas S1: ayudante que ejecuta un caso en su propia subtransaccion y guarda el resultado.
-- Esquema aparte (pocg_t, de postgres); no forma parte del esquema de la PoC.
CREATE SCHEMA pocg_t;
REVOKE ALL ON SCHEMA pocg_t FROM PUBLIC;
CREATE TABLE pocg_t.s1_res(run text, n serial, id text, descr text, esperado text, esperado_txt text,
                           obtenido text, mensaje text, ok boolean, at timestamptz DEFAULT clock_timestamp());
CREATE FUNCTION pocg_t.fail(m text) RETURNS int LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION '%', m; END $$;
GRANT USAGE ON SCHEMA pocg_t TO pocg_app, pocg_fixture, pocg_inject, pocg_observer, pocg_owner;
GRANT EXECUTE ON FUNCTION pocg_t.fail(text) TO pocg_app, pocg_fixture, pocg_inject, pocg_observer, pocg_owner;
-- run_case: rol, guardia on/off, sentencias; esperado = 'OK' o un SQLSTATE; esperado_txt = texto que debe aparecer
-- en constraint o mensaje. Los casos permitidos se deshacen con la marca P0OK1 (nada queda escrito).
CREATE FUNCTION pocg_t.run_case(p_run text, p_id text, p_descr text, p_role text, p_guard boolean, p_stmts text[],
                                p_exp text, p_exp_txt text DEFAULT '') RETURNS boolean LANGUAGE plpgsql AS $$
DECLARE st text; msg text; con text; s text; good boolean;
BEGIN
  BEGIN
    PERFORM set_config('search_path', 'pocg_s1', true);
    PERFORM set_config('pocg.guard', CASE WHEN p_guard THEN 'on' ELSE 'off' END, true);
    PERFORM set_config('role', p_role, true);
    FOREACH s IN ARRAY p_stmts LOOP EXECUTE s; END LOOP;
    RAISE EXCEPTION 'P0OK1' USING ERRCODE = 'P0OK1';
  EXCEPTION WHEN OTHERS THEN
    GET STACKED DIAGNOSTICS st = RETURNED_SQLSTATE, msg = MESSAGE_TEXT, con = CONSTRAINT_NAME;
  END;
  good := CASE WHEN p_exp = 'OK' THEN st = 'P0OK1'
               ELSE st = p_exp AND (coalesce(con,'') || ' ' || coalesce(msg,'')) LIKE '%' || p_exp_txt || '%' END;
  INSERT INTO pocg_t.s1_res(run, id, descr, esperado, esperado_txt, obtenido, mensaje, ok)
  VALUES (p_run, p_id, p_descr, p_exp, p_exp_txt, CASE WHEN st = 'P0OK1' THEN 'OK' ELSE st END,
          CASE WHEN st = 'P0OK1' THEN '' ELSE coalesce(con,'') || ' | ' || coalesce(msg,'') END, good);
  RETURN good;
END $$;
