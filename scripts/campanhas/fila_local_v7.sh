#!/usr/bin/env bash
# LOCAL QUEUE v7 — runs the next 6 legs of local P1 cells in order, waiting out window handoffs
# between the local/cloud supervisors in between.
#
# Each numbered queue file (v6, v7, v10, ...) is a new file rather than an edit to a live one: bash
# reads a running script by byte offset, so editing a chain while it executes corrupts the part it
# has not read yet. Older versions are abandoned, not edited.
#
# perna() retries a leg up to 3 times on a real failure; an interruption (rc=4/143, caused by window
# alternation between the local/cloud supervisors) does not consume an attempt.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campanhas/fila_local_v7.log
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

log "###### LOCAL QUEUE v7 — LB + IMDb CROSS-MODEL PANEL (291 runs, zero cost) ######"

perna "1/6 LB · aided-local reasoning OFF (105 runs) — the clean ON x OFF pair" \
      env SL=on bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b "" postgres off

perna "2/6 I3 · IMDb/PG raw · deepseek-r1 (39 runs)" \
      env BENCH=imdb RAWARM=raw bash "$P" bash "$L" deepseek 3

perna "3/6 I4 · IMDb/PG raw · llama (39 runs)" \
      env BENCH=imdb RAWARM=raw bash "$P" bash "$L" llama 3

perna "4/6 I5 · IMDb/PG raw · mistral (39 runs)" \
      env BENCH=imdb RAWARM=raw bash "$P" bash "$L" mistral 3

perna "5/6 I6 · IMDb/PG raw · deepseek-llama (39 runs)" \
      env BENCH=imdb RAWARM=raw bash "$P" bash "$L" deepseek-llama 3

perna "6/6 W2 · writer qwen3:8b +reasoning (~30 runs) — COVERAGE, resuming from 36" \
      env SL=on bash "$P" bash "$L" qwen 3 off qwen3:8b on

log "###### LOCAL QUEUE v7 DONE ######"
