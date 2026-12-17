#!/usr/bin/env bash
# Bateria formal v0.3.7 de PoC-G: SOLO mecanismo advisory, DOS pasadas independientes, perfil full SIN reducir, SIN reutilizar
# ninguna etapa de otro commit ni de otra pasada (la evidencia de v0.3.6 queda en results/v036 como HISTORICA). PostgreSQL 16 LOCAL
# (no valida Supabase). Mismas semillas que v0.3.6: pasada 1 = 1001 (mezcla 1001/1002), pasada 2 = 2002 (mezcla 2002/2003).
# Etapas nuevas: rscen (V-R) e integrity (V-I). Tras cada bloque se guarda una copia de environment.json por bloque (en v0.3.6 el
# del bloque C se sobrescribio con el del D).
# Uso: scripts/v037.sh <A|B|C|D>
set -euo pipefail
cd "$(dirname "$0")/.."
R=results/v037
NONMIX="behaviors coverage deadlock mutations deterministic kscen rscen integrity temporal int19 a1reg race starvation cost"
run() { ./run.sh full "$@"; }
keep_env() { cp "$1/environment.json" "$1/environment_bloque_$2.json"; }
case "${1:?bloque}" in
  A) run --pass 1 --lock-mech advisory --out $R/advisory_pass1 --stages $NONMIX; keep_env $R/advisory_pass1 A ;;
  B) run --pass 1 --lock-mech advisory --out $R/advisory_pass1 --stages mix;     keep_env $R/advisory_pass1 B ;;
  C) run --pass 2 --lock-mech advisory --out $R/advisory_pass2 --stages $NONMIX; keep_env $R/advisory_pass2 C ;;
  D) run --pass 2 --lock-mech advisory --out $R/advisory_pass2 --stages mix;     keep_env $R/advisory_pass2 D ;;
  *) echo "bloque desconocido"; exit 2 ;;
esac
