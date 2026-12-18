-- PoC-G v0.3.8, etapa 1: estados nuevos aprobados (X1). Se aplica DESPUES de schema.sql.
-- Perfil: 'pending' pasa a llamarse 'provisioned'. Membresia: se anade 'pending'.
-- En la etapa 2 se integrara en schema.sql, cuando las operaciones usen los estados nuevos.
-- Mientras tanto, la bateria v0.3.7 NO usa este fichero (sigue con schema.sql tal cual).
ALTER TABLE profiles DROP CONSTRAINT profiles_account_status_check;
ALTER TABLE profiles ADD CONSTRAINT profiles_account_status_check
  CHECK (account_status IN ('provisioned', 'active'));
ALTER TABLE memberships DROP CONSTRAINT memberships_status_check;
ALTER TABLE memberships ADD CONSTRAINT memberships_status_check
  CHECK (status IN ('pending', 'active', 'suspended', 'removed'));
