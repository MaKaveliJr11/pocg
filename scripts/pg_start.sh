#!/usr/bin/env bash
# Arranca una instancia PostgreSQL LOCAL, dedicada y reproducible para PoC-G.
# No es Supabase. Parametros fijados en pocg.conf (se regeneran en cada arranque).
set -euo pipefail
PGBIN=${PGBIN:-$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)}
BASE=${POCG_BASE:-/var/lib/pocg}
PGDATA=${POCG_PGDATA:-$BASE/pgdata}
PORT=${POCG_PORT:-54329}
LOG=${POCG_PG_LOG:-$BASE/postgres.log}
run() { if [ "$(id -u)" = 0 ]; then runuser -u postgres -- "$@"; else "$@"; fi; }

mkdir -p "$BASE"; [ "$(id -u)" = 0 ] && chown postgres:postgres "$BASE"
if [ ! -f "$PGDATA/PG_VERSION" ]; then
  echo "[pg_start] initdb en $PGDATA"
  run "$PGBIN/initdb" -D "$PGDATA" -U postgres -A trust --encoding=UTF8 --locale=C.UTF-8 >/dev/null
  echo "include_if_exists = 'pocg.conf'" >> "$PGDATA/postgresql.conf"
fi
cat > "$PGDATA/pocg.conf" <<CONF
# Generado por scripts/pg_start.sh (PoC-G, instancia local)
port = $PORT
listen_addresses = '127.0.0.1'
unix_socket_directories = '$BASE'
max_connections = 400
shared_buffers = 256MB
# Ajustes de velocidad SOLO para la prueba local; no afectan a la semantica de bloqueos:
fsync = off
synchronous_commit = off
full_page_writes = off
# Parametros exigidos por C.2:
default_transaction_isolation = 'read committed'
log_lock_waits = on
deadlock_timeout = 1s
track_commit_timestamp = on
log_line_prefix = '%m [%p] xid=%x app=%a '
log_destination = 'stderr'
logging_collector = off
CONF
[ "$(id -u)" = 0 ] && chown postgres:postgres "$PGDATA/pocg.conf"
if run "$PGBIN/pg_ctl" -D "$PGDATA" status >/dev/null 2>&1; then
  echo "[pg_start] ya en marcha; reiniciando para aplicar pocg.conf"
  run "$PGBIN/pg_ctl" -D "$PGDATA" -m fast -w restart -l "$LOG" >/dev/null
else
  run "$PGBIN/pg_ctl" -D "$PGDATA" -w start -l "$LOG" >/dev/null
fi
chmod 644 "$LOG" 2>/dev/null || true
PSQL="$PGBIN/psql -h 127.0.0.1 -p $PORT -U postgres -X -q -v ON_ERROR_STOP=1"
# v0.3.8 (DR6-1, DR6-3b; docs/DISENO_v038.md §12.3): roles separados. Ninguno es superusuario ni propietario salvo pocg_owner,
# que no tiene login. pocg_observer: lectura + pg_monitor (pg_stat_activity/pg_locks de otras sesiones) + pg_signal_backend.
for spec in "pocg_owner NOLOGIN" "pocg_app LOGIN" "pocg_fixture LOGIN" "pocg_inject LOGIN" "pocg_observer LOGIN"; do
  r=${spec%% *}; a=${spec#* }
  $PSQL -d postgres -tc "SELECT 1 FROM pg_roles WHERE rolname='$r'" | grep -q 1 || \
    $PSQL -d postgres -c "CREATE ROLE $r $a NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
done
$PSQL -d postgres -tc "SELECT 1 FROM pg_database WHERE datname='pocg'" | grep -q 1 || \
  $PSQL -d postgres -c "CREATE DATABASE pocg OWNER pocg_owner"
$PSQL -d postgres -c "ALTER DATABASE pocg OWNER TO pocg_owner"
$PSQL -d pocg -c "REVOKE TEMPORARY ON DATABASE pocg FROM PUBLIC"
$PSQL -d pocg -c "REVOKE CREATE ON SCHEMA public FROM PUBLIC"
$PSQL -d pocg -c "GRANT SET ON PARAMETER session_replication_role TO pocg_inject"
$PSQL -d postgres -c "GRANT pg_monitor, pg_signal_backend TO pocg_observer"
# Retirada del rol antiguo pocg_test (§12.3.1), si existe: propiedad y privilegios residuales en CADA base de datos, y despues
# DROP ROLE. Asi, cualquier DSN o script que siga usando pocg_test falla al conectar (falla cerrada).
if $PSQL -d postgres -tc "SELECT 1 FROM pg_roles WHERE rolname='pocg_test'" | grep -q 1; then
  for d in $($PSQL -d postgres -Atc "SELECT datname FROM pg_database WHERE datallowconn"); do
    $PSQL -d "$d" -c "REASSIGN OWNED BY pocg_test TO pocg_owner" -c "DROP OWNED BY pocg_test"
  done
  $PSQL -d postgres -c "DROP ROLE pocg_test"
  echo "[pg_start] rol antiguo pocg_test retirado"
fi
echo "[pg_start] listo: $($PSQL -d pocg -Atc 'select version()')"
