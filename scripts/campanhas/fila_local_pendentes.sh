#!/usr/bin/env bash
# FILA LOCAL — PENDENTES: remaining local-campaign cells, ordered cheapest/most-decisive first.
#
#   Runs each leg via peak_local.sh + p1_local.sh, retrying on real failures (up to 3x) but not
#   counting window-switch interruptions (rc=4/143) against that budget — the SIGSTOP pauses the
#   process, not the clock, so the leg simply resumes. Costs no money, only local-window time.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campanhas/fila_local_pendentes.log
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

log "###### LOCAL QUEUE — PENDING (179 runs, zero cost) ######"

perna "1/6 SL1 · close q85+q96 (2 runs, n=5)" \
      env ONLY="q85 q96" SL=on bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b

perna "2/6 W1 · writer deepseek-coder (14 runs)" \
      env SL=on bash "$P" bash "$L" qwen 3 off deepseek-coder:6.7b

perna "3/6 M2b · TPC-DS/MySQL raw noplan (15 runs)" \
      env RAWARM=raw STORE_NAME=tpcds_mysql INDEX_STORE_NAME=index_tpcds_mysql \
      bash "$P" bash "$L" qwen 3 off "" "" mysql

perna "4/6 W2 · writer qwen3:8b +reasoning (43 runs) — REINSTATED" \
      env SL=on bash "$P" bash "$L" qwen 3 off qwen3:8b on

perna "5/6 L4 · aided-local without schema (105 runs) — the missing side of the schema axis" \
      bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b

perna "6/6 LB · aided-local reasoning OFF (105 runs) — the clean pair ON x OFF" \
      env SL=on bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b "" postgres off

log "###### LOCAL QUEUE COMPLETE ######"
