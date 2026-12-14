#!/usr/bin/env bash
# CLOUD QUEUE — cross-model COVERAGE cells (P1-1b mistral, P1-1c deepseek-r1), run once all cloud
# headline cells are closed. offpeak.sh holds spending to the cheap window.
#
# Acts on each leg's exit code and stops the chain on failure instead of only logging it, since a
# coverage leg must never run silently past a cell that needs investigation.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campaigns/cloud_queue_coverage.log
log(){ echo "[$(date '+%d/%m %H:%M:%S')] $*" | tee -a "$LOG"; }
O=scripts/campaigns/offpeak.sh
P=scripts/campaigns/p1_cloud.sh

_balance(){
  local k; k=$(grep -m1 '^KEY_DEEPSEEK=' .env | cut -d= -f2- | tr -d '"'"'"' ')
  curl -s --max-time 20 https://api.deepseek.com/user/balance -H "Authorization: Bearer $k" \
    | .venv/bin/python -c "import sys,json;print(json.load(sys.stdin)['balance_infos'][0]['total_balance'])" 2>/dev/null
}
_check_balance(){
  local s; s=$(_balance); log "   balance: US\$ ${s:-?}"
  if [ -n "${s:-}" ] && [ "$(echo "$s < 1.00" | bc -l 2>/dev/null)" = "1" ]; then
    log "BALANCE BELOW US\$1.00 — stopping BEFORE spending. Top up and relaunch."; exit 9
  fi
}
_busy(){
  for p in $(pgrep -f "venv/bin/python( -[^ ]+)* scripts/run_matrix" 2>/dev/null); do
    st=$(ps -o state= -p "$p" 2>/dev/null | tr -d ' ')
    [ -n "$st" ] && [ "$st" != "T" ] && return 0
  done
  return 1
}

log "###### CLOUD QUEUE — cross-model COVERAGE ######"
log "waiting for the machine (offpeak holds spending until the cheap window)"
while _busy; do sleep 300; done
log "machine free — proceeding"

_check_balance
log "1/2 P1-1b — mistral finds · flash writes (COVERAGE · 63 runs)"
bash "$O" bash "$P" mistral deepseek-v4-flash 3
_RC=$?
log "   P1-1b exit=$_RC · balance: US\$ $(_balance)"
if [ "$_RC" -ne 0 ]; then
  log "###### P1-1b FAILED (rc=$_RC) — STOPPING to investigate ######"
  log "   check .cache/matrix_failures.log and the containers before relaunching"
  exit "$_RC"
fi

_check_balance
log "2/2 P1-1c — deepseek-r1 finds · flash writes (COVERAGE · 63 runs)"
bash "$O" bash "$P" deepseek deepseek-v4-flash 3
log "   P1-1c exit=$? · balance: US\$ $(_balance)"

log "###### COVERAGE DONE — machine free for LOCAL ######"
