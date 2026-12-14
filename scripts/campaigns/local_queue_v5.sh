#!/usr/bin/env bash
# LOCAL QUEUE v5 — runs the remaining local (ollama) P1 cells: IMDb raw (I1/I2), the alternate
# local writer (W2), and the reasoning-off ablation (LB).
#
# This is a new file rather than an edit to the previous queue: bash reads a running script by
# byte offset, so editing a queue file while it is executing corrupts what it hasn't read yet.
# Each leg waits for the machine to be free, retries up to 3 times, and does not count a freeze
# interruption (rc=4/143) as a failure.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campaigns/local_queue_v5.log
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
      log "   ⏸️ $name INTERRUPTED (rc=$rc) — window alternation; attempt not consumed ($pauses/20)"
      sleep 60; continue
    fi
    log "   $name failed (rc=$rc) — attempt $try consumed"
    try=$((try+1)); sleep 300
  done
  log "   $name giving up after 3 real failures"
  return 1
}

log "###### LOCAL QUEUE v5 — I1/I2 ENTER (194 runs, zero cost) ######"

leg "1/5 M2b · TPC-DS/MySQL raw noplan (15 runs)" \
      env RAWARM=raw STORE_NAME=tpcds_mysql INDEX_STORE_NAME=index_tpcds_mysql \
      bash "$P" bash "$L" qwen 3 off "" "" mysql

leg "2/5 I1 · IMDb/PostgreSQL RAW in the P1 regime (39 runs)" \
      env BENCH=imdb RAWARM=raw bash "$P" bash "$L" qwen 3

leg "3/5 I2 · IMDb/MySQL RAW in the P1 regime (39 runs)" \
      env BENCH=imdb RAWARM=raw bash "$P" bash "$L" qwen 3 off "" "" mysql

leg "4/5 W2 · writer qwen3:8b +reasoning (43 runs)" \
      env SL=on bash "$P" bash "$L" qwen 3 off qwen3:8b on

leg "5/5 LB · aided-local reasoning OFF (105 runs) — clean ON x OFF pair" \
      env SL=on bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b "" postgres off

log "###### LOCAL QUEUE v5 DONE ######"
