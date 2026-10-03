#!/usr/bin/env bash
# FILA LOCAL v9 — chain of remaining local-campaign cells (IMDb raw legs + writer coverage).
#
#   Runs each leg (I4/I5/I6 raw IMDb cells, then W2 writer coverage) via peak_local.sh + p1_local.sh,
#   retrying on real failures (up to 3x) but not counting window-switch interruptions (rc=4/143)
#   against that budget. Costs no money — only local-window time.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campanhas/fila_local_v9.log
log(){ echo "[$(date '+%d/%m %H:%M:%S')] $*" | tee -a "$LOG"; }
P=scripts/campanhas/peak_local.sh
L=scripts/campanhas/p1_local.sh

_ocupada(){
  for p in $(pgrep -f "venv/bin/python( -[^ ]+)* scripts/run_matrix" 2>/dev/null); do
    st=$(ps -o state= -p "$p" 2>/dev/null | tr -d ' ')
    [ -n "$st" ] && [ "$st" != "T" ] && return 0
  done
  return 1
}

perna(){
  local nome="$1"; shift
  local try=1 pausas=0 rc
  while [ "$try" -le 3 ]; do
    while _ocupada; do sleep 300; done
    log "$nome (attempt $try/3)"
    "$@" && { log "   ✅ $nome ok"; return 0; }
    rc=$?
    if [ "$rc" -eq 4 ] || [ "$rc" -eq 143 ]; then
      pausas=$((pausas+1))
      [ "$pausas" -gt 20 ] && { log "   ⛔ $nome interrupted 20x — giving up"; return 1; }
      log "   ⏸️ $nome INTERRUPTED (rc=$rc) — window switch; attempt not consumed ($pausas/20)"
      sleep 60; continue
    fi
    log "   ⚠️ $nome failed (rc=$rc) — attempt $try consumed"
    try=$((try+1)); sleep 300
  done
  log "   ⛔ $nome giving up after 3 real failures"
  return 1
}

log "###### LOCAL QUEUE v9 — I3 DROPPED (r1 does not fit the budget), 147 runs ######"

perna "1/4 I4 · IMDb/PG raw · llama (39 runs)" \
      env BENCH=imdb RAWARM=raw bash "$P" bash "$L" llama 3

perna "2/4 I5 · IMDb/PG raw · mistral (39 runs)" \
      env BENCH=imdb RAWARM=raw bash "$P" bash "$L" mistral 3

perna "3/4 I6 · IMDb/PG raw · deepseek-llama (39 runs)" \
      env BENCH=imdb RAWARM=raw bash "$P" bash "$L" deepseek-llama 3

perna "4/4 W2 · writer qwen3:8b +reasoning (~30 runs) — COVERAGE, resuming from 37" \
      env SL=on bash "$P" bash "$L" qwen 3 off qwen3:8b on

log "###### LOCAL QUEUE v9 COMPLETE ######"
