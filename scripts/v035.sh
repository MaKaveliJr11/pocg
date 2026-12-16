#!/usr/bin/env bash
# Ejecucion formal v0.3.5 de PoC-G (PostgreSQL 16 LOCAL; no valida Supabase). Uso: scripts/v035.sh <bloque>
# Cada bloque cabe en < 2 h. Perfil full sin reducir repeticiones. Semillas: pasada 1 = 1001, pasada 2 = 2002.
set -euo pipefail
cd "$(dirname "$0")/.."
R=results/v035
NONMIX="behaviors coverage deadlock mutations deterministic int19 race starvation cost"
run() { ./run.sh full "$@"; }
case "${1:?bloque}" in
  A)  # compuerta: solo C9-7 (y coste) en ambas pasadas; si falla no se ejecuta el resto de su bateria
      run --pass 1 --lock-mech gate --out $R/gate_pass1 --stages starvation cost
      run --pass 2 --lock-mech gate --out $R/gate_pass2 --stages starvation cost
      # advisory pasada 1: C9-7 primero (decision), despues el resto sin mezcla
      run --pass 1 --lock-mech advisory --out $R/advisory_pass1 --stages starvation
      run --pass 1 --lock-mech advisory --out $R/advisory_pass1 --stages $NONMIX ;;
  B)  run --pass 1 --lock-mech advisory --out $R/advisory_pass1 --stages mix ;;
  C)  run --pass 2 --lock-mech advisory --out $R/advisory_pass2 --stages $NONMIX ;;
  D)  run --pass 2 --lock-mech advisory --out $R/advisory_pass2 --stages mix ;;
  E)  # rows (v0.3.4) con O-1: se repite todo salvo la carrera libre, que se CONSERVA de results/full_pass1 (justificado)
      run --pass 1 --lock-mech rows --out $R/rows_pass1 --reuse-from results/full_pass1 --reuse-stages race \
          --stages behaviors coverage deadlock mutations deterministic int19 starvation cost mix ;;
  F)  run --pass 2 --lock-mech rows --out $R/rows_pass2 --reuse-from results/full_pass2 --reuse-stages race \
          --stages behaviors coverage deadlock mutations deterministic int19 starvation cost mix ;;
  *) echo "bloque desconocido"; exit 2 ;;
esac
