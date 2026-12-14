#!/usr/bin/env bash
# LOCAL QUEUE v6 — runs the next 2 legs of local P1 cells in order, waiting out window handoffs
# between the local/cloud supervisors in between.
#
# Each numbered queue file (v6, v7, v10, ...) is a new file rather than an edit to a live one: bash
# reads a running script by byte offset, so editing a chain while it executes corrupts the part it
# has not read yet. Older versions are abandoned, not edited.
#
# leg() retries a leg up to 3 times on a real failure; an interruption (rc=4/143, caused by window
# alternation between the local/cloud supervisors) does not consume an attempt.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campaigns/local_queue_v6.log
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
      log "   ⏸️ $name INTERRUPTED (rc=$rc) — window handoff; attempt not consumed ($pauses/20)"
      sleep 60; continue
    fi
    log "   $name failed (rc=$rc) — attempt $try consumed"
    try=$((try+1)); sleep 300
  done
  log "   $name giving up after 3 real failures"
  return 1
}

log "###### LOCAL QUEUE v6 — LB FIRST (139 runs, zero cost) ######"

leg "1/2 LB · aided-local reasoning OFF (105 runs) — the clean ON x OFF pair" \
      env SL=on bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b "" postgres off

leg "2/2 W2 · writer qwen3:8b +reasoning (~30 runs) — COVERAGE, resuming from 33" \
      env SL=on bash "$P" bash "$L" qwen 3 off qwen3:8b on

log "###### LOCAL QUEUE v6 DONE ######"
