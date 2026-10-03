#!/usr/bin/env bash
# Closes 5 remaining local runs needed for two cells to be correct: L0b (q81, 2/3) and SL1
# (q85/q96, 3/5 each). A cell with a query short of its target n is not "done" even when the total
# run count looks healthy — the consistency rule only applies at the cell's declared n.
#
# Zero dollar cost (local runs). Must not run alongside another local cell (one server, one .env);
# this script waits for the machine to be free. SL=on is required for SL1 — without it the run
# would land in the wrong regime and contaminate the store.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campanhas/fechar_pendencias_local.log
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

log "###### CLOSING LOCAL PENDING RUNS (5 runs) ######"
log "waiting for the machine"
while _ocupada; do sleep 300; done
log "machine free — proceeding"

log "1/2 SL1 · aided-local WITH schema — closing q85 and q96 (4 runs, n=5)"
ONLY="q85 q96" env SL=on bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b
log "   SL1 exit=$?"

log "2/2 L0b · raw qwen — closing q81 (1 run, n=3)"
ONLY="q81" env RAWARM=raw bash "$P" bash "$L" qwen 3
log "   L0b exit=$?"

log "###### LOCAL PENDING RUNS DONE ######"
