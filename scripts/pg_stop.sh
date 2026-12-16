#!/usr/bin/env bash
set -euo pipefail
PGBIN=${PGBIN:-$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)}
PGDATA=${POCG_PGDATA:-${POCG_BASE:-/var/lib/pocg}/pgdata}
run() { if [ "$(id -u)" = 0 ]; then runuser -u postgres -- "$@"; else "$@"; fi; }
run "$PGBIN/pg_ctl" -D "$PGDATA" -m fast -w stop || true
