#!/usr/bin/env bash
# S2: ejecuta un trozo de la bateria contra Supabase y publica TODO lo producido en la rama s2-resultados.
# Plan en ci/s2_plan.env (PROFILE, PASS, STAGES, OUT, TIME_LIMIT_MIN). Reanuda: si bateria/$OUT ya existe en la rama, se
# restaura y `pocg run` salta las etapas ya terminadas (mismo commit y arbol limpio). Las etapas sin terminar se repiten
# desde cero (se borran sus registros parciales: el escritor jsonl anade).
set -uo pipefail
source ci/s2_plan.env
: "${PROFILE:?}" "${PASS:?}" "${OUT:?}"; TIME_LIMIT_MIN=${TIME_LIMIT_MIN:-330}
OUTDIR=results/s2/$OUT; mkdir -p results/s2 /tmp/rest
git fetch -q origin s2-resultados 2>/dev/null || true
if git rev-parse -q --verify origin/s2-resultados >/dev/null && [ -n "$(git ls-tree origin/s2-resultados bateria/$OUT/)" ]; then
  git archive origin/s2-resultados "bateria/$OUT" | tar -x -C /tmp/rest
  if ls /tmp/rest/bateria/$OUT/out.tar.xz.part-* >/dev/null 2>&1; then
    cat /tmp/rest/bateria/$OUT/out.tar.xz.part-* | tar -xJ -C results/s2
    echo "restaurado $OUTDIR: $(ls $OUTDIR | wc -l) ficheros"
  fi
fi
python3 - "$OUTDIR" $STAGES <<'PY'
import json, os, shutil, sys
out, stages = sys.argv[1], sys.argv[2:]
sf = os.path.join(out, "summaries.json")
done = json.load(open(sf)) if os.path.exists(sf) else {}
if not os.path.isdir(out): sys.exit(0)
for st in stages:
    if st in done: continue
    for fn in os.listdir(out):
        if fn == f"{st}.jsonl" or fn.startswith(f"{st}_") or fn == f"server_log_{st}.txt":
            p = os.path.join(out, fn); print("borro parcial", p)
            shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
PY
set +e
timeout --signal=INT --kill-after=5m "${TIME_LIMIT_MIN}m" python -u -m pocg run --profile "$PROFILE" --pass "$PASS" \
  --lock-mech advisory --out "$OUTDIR" ${STAGES:+--stages $STAGES} 2>&1 | tee /tmp/run.log
rc=${PIPESTATUS[0]}; set -e
echo "rc=$rc" | tee -a /tmp/run.log
# Publicar
D=bateria/$OUT; W=/tmp/wt
git config user.name "pocg-ci"; git config user.email "pocg-ci@users.noreply.github.com"
for try in 1 2 3; do
  rm -rf $W; git fetch -q origin s2-resultados && git worktree add -q -f -B s2-resultados-tmp $W origin/s2-resultados || git worktree add -q -f --orphan -b s2-resultados-tmp $W
  rm -rf "$W/$D"; mkdir -p "$W/$D"
  if [ -d "$OUTDIR" ]; then
    tar -cf - -C results/s2 "$OUT" | xz -T0 -6 | split -b 90m - "$W/$D/out.tar.xz.part-"
    for f in summaries.json verdict.json VERDICT.md environment.json SHA256SUMS; do [ -f "$OUTDIR/$f" ] && cp "$OUTDIR/$f" "$W/$D/"; done
  fi
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  mkdir -p "$W/$D/logs"; cp /tmp/run.log "$W/$D/logs/${stamp}_${GITHUB_RUN_ID:-local}.log"
  [ -n "$(git ls-tree origin/s2-resultados bateria/$OUT/logs/ 2>/dev/null)" ] && git archive origin/s2-resultados "bateria/$OUT/logs" | tar -x -C "$W" || true
  echo "plan: PROFILE=$PROFILE PASS=$PASS STAGES='$STAGES' rc=$rc sha=${GITHUB_SHA:-?} run=${GITHUB_RUN_ID:-?}" >> "$W/$D/logs/historial.txt"
  (cd $W && git add -A "$D" && git commit -qm "bateria $OUT rc=$rc ($stamp)" && git push -q origin HEAD:s2-resultados) && break
  sleep 10
done
git worktree remove -f $W || true
exit 0
