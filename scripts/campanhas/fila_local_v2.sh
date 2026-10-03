#!/usr/bin/env bash
# Local experiment queue (v2): runs a fixed sequence of campaign cells (perna = "leg"),
# each retried up to 3 times with backoff, waiting for the local GPU/server to be free.
# A window-handoff interruption (rc=4 or 143) does not count as a real failure/attempt.
#
# NOTE: queue scripts are versioned as new files (v2, v8, ...) rather than edited in place —
# bash reads a running script by byte offset, so editing a live chain corrupts execution.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campanhas/fila_local_v2.log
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

log "###### LOCAL QUEUE v2 — decomposition first (295 runs, zero cost) ######"

perna "1/6 W1 · writer deepseek-coder — closing q85+q96 (4 runs)" \
      env SL=on bash "$P" bash "$L" qwen 3 off deepseek-coder:6.7b

perna "2/6 L0c · qwen RAW n=3 -> n=5 (23 runs) — the local MONOLITHIC side" \
      env RAWARM=raw bash "$P" bash "$L" qwen 5

perna "3/6 L4 · aided-local WITHOUT schema (105 runs) — the local DECOMPOSED side" \
      bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b

perna "4/6 M2b · TPC-DS/MySQL raw noplan (15 runs)" \
      env RAWARM=raw STORE_NAME=tpcds_mysql INDEX_STORE_NAME=index_tpcds_mysql \
      bash "$P" bash "$L" qwen 3 off "" "" mysql

perna "5/6 W2 · writer qwen3:8b +reasoning (43 runs)" \
      env SL=on bash "$P" bash "$L" qwen 3 off qwen3:8b on

perna "6/6 LB · aided-local reasoning OFF (105 runs) — clean ON x OFF pair" \
      env SL=on bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b "" postgres off

log "###### LOCAL QUEUE v2 COMPLETE ######"
