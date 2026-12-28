#!/usr/bin/env bash
# S2: ejecuta la bateria contra Supabase por trozos y publica TODO en la rama s2-resultados (bateria/<OUT>/).
# Plan en ci/s2_plan.env:
#   PROFILE, STAGES, TIME_LIMIT_MIN y, o bien PASS + OUT (una pasada), o bien PASSES="1 2" + OUT_PREFIX (varias pasadas;
#   OUT = <OUT_PREFIX>_p<n>), y opcionalmente AUTO_CHAIN=1 + MAX_CHAIN.
# Reanudacion: se restaura bateria/<OUT> de la rama; `pocg run` salta las etapas terminadas (mismo arbol del arnes) y las
# etapas de escenarios continuan desde su ultimo bloque terminado. Las demas etapas sin terminar se repiten desde cero.
# Con AUTO_CHAIN=1 el trabajo se vuelve a lanzar (workflow_dispatch) mientras quede bateria y haya habido progreso.
set -uo pipefail
source ci/s2_plan.env
: "${PROFILE:?}"; TIME_LIMIT_MIN=${TIME_LIMIT_MIN:-330}; CHAIN=${CHAIN:-0}; MAX_CHAIN=${MAX_CHAIN:-30}
RESUMABLE="kscen rscen pscen vscen"
# START_AFTER_UTC (opcional): no correr antes de esa hora (descanso de la base); no encadena.
if [ -n "${START_AFTER_UTC:-}" ] && [ "$(date -u +%s)" -lt "$(date -u -d "$START_AFTER_UTC" +%s)" ]; then
  echo "antes de START_AFTER_UTC=$START_AFTER_UTC: no se corre (descanso de la base)"; exit 0
fi
# Latencia: si el runner cayo lejos de us-east-1, relanzar el trabajo para obtener otro (no cambia ninguna prueba).
LAT_MAX_MS=${LAT_MAX_MS:-12}; RETRY=${RETRY:-0}; MAX_RETRY=${MAX_RETRY:-25}
read LAT LOC < <(PYTHONPATH=. python3 ci/s2_latency.py || echo "999 error_midiendo")
echo "latencia p50=${LAT} ms ubicacion=${LOC} (intento ${RETRY})"
if [ "${AUTO_CHAIN:-0}" = "1" ] && python3 -c "import sys; sys.exit(0 if float('$LAT') > $LAT_MAX_MS else 1)" && [ "$RETRY" -lt "$MAX_RETRY" ]; then
  echo "runner lejano: se relanza (RETRY=$((RETRY+1)))"
  gh workflow run s2-bateria.yml --ref "${GITHUB_REF_NAME:-v038-impl}" -f chain=$CHAIN -f retry=$((RETRY+1))
  exit 0
fi
mkdir -p results/s2
git fetch -q origin s2-resultados 2>/dev/null || true

restore() {  # $1 = OUT
  rm -rf "results/s2/$1" /tmp/rest; mkdir -p /tmp/rest
  if git rev-parse -q --verify origin/s2-resultados >/dev/null && [ -n "$(git ls-tree origin/s2-resultados bateria/$1/)" ]; then
    git archive origin/s2-resultados "bateria/$1" | tar -x -C /tmp/rest
    ls /tmp/rest/bateria/$1/out.tar.xz.part-* >/dev/null 2>&1 && cat /tmp/rest/bateria/$1/out.tar.xz.part-* | tar -xJ -C results/s2
  fi
}
progress() {  # firma de progreso: etapas terminadas + bloques terminados
  python3 - "results/s2/$1" $STAGES <<'PY'
import json, os, sys, glob
out, st = sys.argv[1], sys.argv[2:]
sf = os.path.join(out, "summaries.json")
done = json.load(open(sf)) if os.path.exists(sf) else {}
n = sum(1 for s in st if s in done)
units = sum(open(p, encoding="utf-8", errors="replace").read().count('"kind": "_unit_done"') for p in glob.glob(os.path.join(out, "*.jsonl")))
print(f"{n} {len(st)} {units}")
PY
}

if [ -n "${PASSES:-}" ]; then
  PASS=""; for pn in $PASSES; do
    o="${OUT_PREFIX:?}_p$pn"; restore "$o"; read n tot u < <(progress "$o")
    echo "pasada $pn ($o): $n/$tot etapas"
    if [ "$n" -lt "$tot" ]; then PASS=$pn; OUT=$o; break; fi
  done
  [ -z "$PASS" ] && { echo "todas las pasadas completas; nada que hacer"; exit 0; }
else
  : "${PASS:?}" "${OUT:?}"; restore "$OUT"
fi
OUTDIR=results/s2/$OUT
read n0 tot u0 < <(progress "$OUT")
echo "== trozo CHAIN=$CHAIN PASS=$PASS OUT=$OUT: $n0/$tot etapas, $u0 bloques al empezar"
# registros parciales de etapas NO reanudables sin terminar (el escritor jsonl anade)
python3 - "$OUTDIR" "$RESUMABLE" $STAGES <<'PY'
import json, os, shutil, sys
out, resumable, stages = sys.argv[1], sys.argv[2].split(), sys.argv[3:]
if not os.path.isdir(out): sys.exit(0)
sf = os.path.join(out, "summaries.json")
done = json.load(open(sf)) if os.path.exists(sf) else {}
for st in stages:
    if st in done or st in resumable: continue
    for fn in os.listdir(out):
        if fn == f"{st}.jsonl" or fn.startswith(f"{st}_") or fn == f"server_log_{st}.txt":
            p = os.path.join(out, fn); print("borro parcial", p)
            shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
PY
# esquemas de prueba huerfanos de trabajos cortados (los trabajos van en serie: grupo de concurrencia s2)
python3 - <<'PY'
from pocg import pgconn, config
with pgconn.connect(config.ADMIN_DSN, autocommit=True) as c:
    rows = c.execute(r"SELECT nspname FROM pg_namespace WHERE nspname ~ '^pocg_[0-9a-f]{10}(_[a-z0-9]+)*$'").fetchall()
    for (n,) in rows:
        c.execute(f'DROP SCHEMA "{n}" CASCADE'); print("esquema huerfano borrado:", n)
PY
# FIRST_STAGES (opcional): etapas que corren primero en cada pasada, con la base descansada (ver docs/EVIDENCIA_S2.md,
# diagnostico: la instancia gratuita de Supabase se degrada tras horas de carga). Solo cambia el orden, no las pruebas.
RUN_STAGES="$STAGES"
if [ -n "${FIRST_STAGES:-}" ]; then
  pend=$(python3 - "$OUTDIR" $FIRST_STAGES <<'PY'
import json, os, sys
sf = os.path.join(sys.argv[1], "summaries.json"); done = json.load(open(sf)) if os.path.exists(sf) else {}
print(" ".join(s for s in sys.argv[2:] if s not in done))
PY
)
  [ -n "$pend" ] && { RUN_STAGES="$FIRST_STAGES"; echo "primero: $FIRST_STAGES (pendientes: $pend)"; }
fi
export POCG_DEADLINE=$(( $(date +%s) + (TIME_LIMIT_MIN - 45) * 60 ))
set +e
timeout --signal=INT --kill-after=5m "${TIME_LIMIT_MIN}m" python -u -m pocg run --profile "$PROFILE" --pass "$PASS" \
  --lock-mech advisory --out "$OUTDIR" ${RUN_STAGES:+--stages $RUN_STAGES} 2>&1 | tee /tmp/run.log
rc=${PIPESTATUS[0]}
read n1 tot u1 < <(progress "$OUT")
echo "rc=$rc etapas $n0->$n1 de $tot, bloques $u0->$u1" | tee -a /tmp/run.log
# Publicar
D=bateria/$OUT; W=/tmp/wt
git config user.name "pocg-ci"; git config user.email "pocg-ci@users.noreply.github.com"
for try in 1 2 3; do
  rm -rf $W; git worktree prune
  git fetch -q origin s2-resultados && git worktree add -q -f -B s2-resultados-tmp $W origin/s2-resultados
  rm -rf "$W/$D"; mkdir -p "$W/$D/logs"
  [ -n "$(git ls-tree origin/s2-resultados bateria/$OUT/logs/ 2>/dev/null)" ] && git archive origin/s2-resultados "bateria/$OUT/logs" | tar -x -C "$W"
  if [ -d "$OUTDIR" ]; then
    tar -cf - -C results/s2 "$OUT" | xz -T0 -6 | split -b 90m - "$W/$D/out.tar.xz.part-"
    for f in summaries.json verdict.json VERDICT.md environment.json SHA256SUMS; do [ -f "$OUTDIR/$f" ] && cp "$OUTDIR/$f" "$W/$D/"; done
  fi
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  cp /tmp/run.log "$W/$D/logs/${stamp}_${GITHUB_RUN_ID:-local}.log"
  echo "$stamp CHAIN=$CHAIN RETRY=$RETRY lat=${LAT}ms loc=$LOC PROFILE=$PROFILE PASS=$PASS rc=$rc etapas $n0->$n1/$tot bloques $u0->$u1 sha=${GITHUB_SHA:-?} run=${GITHUB_RUN_ID:-?}" >> "$W/$D/logs/historial.txt"
  (cd $W && git add -A "$D" && git commit -qm "bateria $OUT CHAIN=$CHAIN rc=$rc etapas $n1/$tot" && git push -q origin HEAD:s2-resultados) && break
  sleep 15
done
git worktree remove -f $W || true
# Encadenar
if [ "${AUTO_CHAIN:-0}" = "1" ]; then
  more=0
  if [ "$n1" -lt "$tot" ]; then more=1
  elif [ -n "${PASSES:-}" ]; then for pn in $PASSES; do [ "$pn" -gt "$PASS" ] && more=1; done
    # PAUSE_BETWEEN_PASSES=1: al cerrar una pasada no se encadena; la siguiente se lanza a mano tras el descanso.
    [ "$more" = 1 ] && [ "${PAUSE_BETWEEN_PASSES:-0}" = "1" ] && { echo "pasada $PASS completa: pausa entre pasadas (descanso de la base)"; more=0; }
  fi
  if [ "$more" = 1 ] && [ "$CHAIN" -lt "$MAX_CHAIN" ] && { [ "$n1" -gt "$n0" ] || [ "$u1" -gt "$u0" ] || [ "$n1" -eq "$tot" ]; }; then
    echo "encadenando: CHAIN=$((CHAIN+1))"; gh workflow run s2-bateria.yml --ref "${GITHUB_REF_NAME:-v038-impl}" -f chain=$((CHAIN+1)) -f retry=0
  else
    echo "sin encadenar (more=$more CHAIN=$CHAIN progreso etapas $n0->$n1 bloques $u0->$u1)"
  fi
fi
exit 0
