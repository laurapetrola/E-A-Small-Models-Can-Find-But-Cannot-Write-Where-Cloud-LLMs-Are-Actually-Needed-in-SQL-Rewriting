#!/usr/bin/env bash
# LOCAL QUEUE v10 — final local-queue leg: writer coverage only. The IMDb cross-model panel that an
# earlier version of this queue planned was abandoned after measurement showed it was not viable:
# of five models, only qwen3:8b completed the Join Order Benchmark within budget (median 205s/run);
# deepseek-r1 completed zero of 13 queries in 19 attempts, and llama's median run took ~1h46. That
# non-viability is itself a reportable result (the bottleneck in practice is fitting the budget, not
# find/write quality), so the stores from those attempts are kept, not deleted.
#
# Each numbered queue file (v6, v7, v10, ...) is a new file rather than an edit to a live one: bash
# reads a running script by byte offset, so editing a chain while it executes corrupts the part it
# has not read yet. Older versions are abandoned, not edited.
#
# perna() retries a leg up to 3 times on a real failure; an interruption (rc=4/143, caused by window
# alternation between the local/cloud supervisors) does not consume an attempt.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campanhas/fila_local_v10.log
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
      log "   ⏸️ $nome INTERRUPTED (rc=$rc) — window handoff; attempt not consumed ($pausas/20)"
      sleep 60; continue
    fi
    log "   ⚠️ $nome failed (rc=$rc) — attempt $try consumed"
    try=$((try+1)); sleep 300
  done
  log "   ⛔ $nome giving up after 3 real failures"
  return 1
}

log "###### LOCAL QUEUE v10 — IMDb PANEL ABORTED, only W2 (~30 runs) ######"

perna "1/1 W2 · writer qwen3:8b +reasoning (~30 runs) — closes the local writer axis" \
      env SL=on bash "$P" bash "$L" qwen 3 off qwen3:8b on

log "###### LOCAL QUEUE v10 DONE — end of the P1 campaign ######"
