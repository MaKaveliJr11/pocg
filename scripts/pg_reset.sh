#!/usr/bin/env bash
# Borra por completo la instancia local (datos y log).
set -euo pipefail
"$(dirname "$0")/pg_stop.sh" || true
rm -rf "${POCG_BASE:-/var/lib/pocg}/pgdata" "${POCG_BASE:-/var/lib/pocg}/postgres.log"
