#!/usr/bin/env bash
# LOCAL QUEUE v3 — chain ordered to close the decomposition contrast (L0c/L4) first.
#
#   Runs each leg via peak_local.sh + p1_local.sh, retrying on real failures (up to 3x) but not
#   counting window-switch interruptions (rc=4/143) against that budget. Costs no money — only
#   local-window time. L0c (raw) and L4 (aided-local, no schema) must both stay schema-OFF to form
#   a clean pair; see p1_local.sh for the SL/SUF contamination rule.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campaigns/local_queue_v3.log
log(){ echo "[$(date '+%d/%m %H:%M:%S')] $*" | tee -a "$LOG"; }
P=scripts/campaigns/peak_local.sh
L=scripts/campaigns/p1_local.sh

_busy(){
  for p in $(pgrep -f "venv/bin/python( -[^ ]+)* scripts/run_matrix" 2>/dev/null); do
    st=$(ps -o state= -p "$p" 2>/dev/null | tr -d ' ')
    [ -n "$st" ] && [ "$st" != "T" ] && return 0
  done
  return 1
}

leg(){
  local name="$1"; shift
  local try=1 pauses=0 rc
  while [ "$try" -le 3 ]; do
    while _busy; do sleep 300; done
    log "$name (attempt $try/3)"
    "$@" && { log "   $name ok"; return 0; }
    rc=$?
    if [ "$rc" -eq 4 ] || [ "$rc" -eq 143 ]; then
      pauses=$((pauses+1))
      [ "$pauses" -gt 20 ] && { log "   $name interrupted 20x — giving up"; return 1; }
      log "   ⏸️ $name INTERRUPTED (rc=$rc) — window switch; attempt not consumed ($pauses/20)"
      sleep 60; continue
    fi
    log "   $name failed (rc=$rc) — attempt $try consumed"
    try=$((try+1)); sleep 300
  done
  log "   $name giving up after 3 real failures"
  return 1
}

log "###### LOCAL QUEUE v3 — decomposition first (400 runs, zero cost) ######"

leg "1/7 W1 · writer deepseek-coder — close q85+q96 (4 runs)" \
      env SL=on bash "$P" bash "$L" qwen 3 off deepseek-coder:6.7b

leg "2/7 L0c · qwen RAW n=3 -> n=5 (23 runs) — the local MONOLITHIC side" \
      env RAWARM=raw bash "$P" bash "$L" qwen 5

leg "3/7 L4 · aided-local without schema (105 runs) — the local DECOMPOSED side" \
      bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b

leg "4/7 L5 · aided-local of deepseek-r1 (105 runs) — closes the aided-local LINE" \
      bash "$P" bash "$L" deepseek 5 off qwen2.5-coder:7b

leg "5/7 M2b · TPC-DS/MySQL raw noplan (15 runs)" \
      env RAWARM=raw STORE_NAME=tpcds_mysql INDEX_STORE_NAME=index_tpcds_mysql \
      bash "$P" bash "$L" qwen 3 off "" "" mysql

leg "6/7 W2 · writer qwen3:8b +reasoning (43 runs)" \
      env SL=on bash "$P" bash "$L" qwen 3 off qwen3:8b on

leg "7/7 LB · aided-local reasoning OFF (105 runs) — clean pair ON x OFF" \
      env SL=on bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b "" postgres off

log "###### LOCAL QUEUE v3 COMPLETE ######"
