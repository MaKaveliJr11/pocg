#!/usr/bin/env bash
# Uso: ./run.sh smoke | full | <cualquier argumento de `python -m pocg run`>
#   ./run.sh smoke                      muestra reducida (NO es aprobacion; ver README)
#   ./run.sh full                       TODAS las repeticiones de C.10, 2 pasadas con semillas distintas
#   ./run.sh full --pass 1              solo una pasada
#   ./run.sh full --pass 1 --stages race  solo una etapa (para repartir el tiempo; los resumenes se acumulan en --out)
set -euo pipefail
cd "$(dirname "$0")"
[ -d .venv ] || { python3 -m venv .venv; .venv/bin/pip install -q -r requirements.txt; }
./scripts/pg_start.sh
profile=${1:?uso: ./run.sh smoke|full [opciones]}; shift
exec .venv/bin/python -m pocg run --profile "$profile" "$@"
