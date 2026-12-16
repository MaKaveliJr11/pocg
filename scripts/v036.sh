#!/usr/bin/env bash
# Bateria formal v0.3.6 de PoC-G: SOLO mecanismo advisory (claves de 64 bits), DOS pasadas independientes, perfil full SIN
# reducir, SIN reutilizar ninguna etapa de otro commit ni de otra pasada. PostgreSQL 16 LOCAL (no valida Supabase).
# Semillas: pasada 1 = 1001 (mezcla 1001/1002), pasada 2 = 2002 (mezcla 2002/2003). Cada bloque cabe en < 2 h.
# Uso: scripts/v036.sh <A|B|C|D>
set -euo pipefail
cd "$(dirname "$0")/.."
R=results/v036
NONMIX="behaviors coverage deadlock mutations deterministic kscen temporal int19 a1reg race starvation cost"
run() { ./run.sh full "$@"; }
case "${1:?bloque}" in
  A) run --pass 1 --lock-mech advisory --out $R/advisory_pass1 --stages $NONMIX ;;
  B) run --pass 1 --lock-mech advisory --out $R/advisory_pass1 --stages mix ;;
  C) run --pass 2 --lock-mech advisory --out $R/advisory_pass2 --stages $NONMIX ;;
  D) run --pass 2 --lock-mech advisory --out $R/advisory_pass2 --stages mix ;;
  *) echo "bloque desconocido"; exit 2 ;;
esac
