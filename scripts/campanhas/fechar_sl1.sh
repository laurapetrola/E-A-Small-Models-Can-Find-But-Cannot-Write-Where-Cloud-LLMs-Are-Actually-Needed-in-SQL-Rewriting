#!/usr/bin/env bash
# Closes out the SL1 cell (aided-local qwen WITH schema-linking, n=5) by running the
# last 3 missing runs for q85/q96, so the cell reaches n=5 for the consistency rule
# (>=3 lands in 5). SL=on is required — without it the run lands in the no-schema
# regime and contaminates the store (this exact store was hit by that bug once already).
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campanhas/fechar_sl1.log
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

log "###### CLOSING SL1 — q85 and q96 (3 runs to reach n=5) ######"
log "waiting for the machine"
while _ocupada; do sleep 300; done
log "machine free — taking over"

ONLY="q85 q96" env SL=on bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b
log "   SL1 exit=$?"
log "###### DONE — check with: python scripts/cell_status.py p1_qwen_aided_local_schemalink ######"
