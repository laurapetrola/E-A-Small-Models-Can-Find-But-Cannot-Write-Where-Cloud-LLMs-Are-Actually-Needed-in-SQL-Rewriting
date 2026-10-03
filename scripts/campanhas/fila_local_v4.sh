#!/usr/bin/env bash
# FILA LOCAL v4 — chain closing the decomposition contrast (L4/L5) plus writer/engine coverage.
#
#   Runs each leg via peak_local.sh + p1_local.sh, retrying on real failures (up to 3x) but not
#   counting window-switch interruptions (rc=4/143) against that budget. Costs no money — only
#   local-window time. L4/L5 must stay schema-OFF to pair cleanly with the raw and schema-linked
#   cells; see p1_local.sh for the SL/SUF contamination rule.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campanhas/fila_local_v4.log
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

log "###### LOCAL QUEUE v4 — L4 REQUEUED (373 runs, zero cost) ######"

perna "1/5 L4 · aided-local without schema (105 runs) — the local DECOMPOSED side" \
      bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b

perna "2/5 L5 · aided-local of deepseek-r1 (105 runs) — closes the aided-local LINE" \
      bash "$P" bash "$L" deepseek 5 off qwen2.5-coder:7b

perna "3/5 M2b · TPC-DS/MySQL raw noplan (15 runs)" \
      env RAWARM=raw STORE_NAME=tpcds_mysql INDEX_STORE_NAME=index_tpcds_mysql \
      bash "$P" bash "$L" qwen 3 off "" "" mysql

perna "4/5 W2 · writer qwen3:8b +reasoning (43 runs)" \
      env SL=on bash "$P" bash "$L" qwen 3 off qwen3:8b on

perna "5/5 LB · aided-local reasoning OFF (105 runs) — clean pair ON x OFF" \
      env SL=on bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b "" postgres off

log "###### LOCAL QUEUE v4 COMPLETE ######"
