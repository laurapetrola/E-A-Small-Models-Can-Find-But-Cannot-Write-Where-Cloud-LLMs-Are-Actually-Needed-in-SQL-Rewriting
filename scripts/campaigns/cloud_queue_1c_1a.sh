#!/usr/bin/env bash
# CLOUD QUEUE — remaining cross-model coverage cells: P1-1c (deepseek-r1 FIND) then P1-1a (llama
# FIND), both WRITE=flash. Stopping mid-chain on low balance (exit 9) is expected and fine, since
# both cells here are coverage, not headline. offpeak.sh holds spending to the cheap window.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campaigns/cloud_queue_1c_1a.log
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
    log "BALANCE BELOW US\$ 1.00 — stopping BEFORE spending. Top up and relaunch."; exit 9
  fi
}
_busy(){
  for p in $(pgrep -f "venv/bin/python( -[^ ]+)* scripts/run_matrix" 2>/dev/null); do
    st=$(ps -o state= -p "$p" 2>/dev/null | tr -d ' ')
    [ -n "$st" ] && [ "$st" != "T" ] && return 0
  done
  return 1
}

log "###### CLOUD QUEUE — P1-1c and P1-1a (remaining coverage) ######"
while _busy; do sleep 300; done

_check_balance
log "1/2 P1-1c — deepseek-r1 FINDs · flash WRITEs (10/63 · ~53 remaining)"
bash "$O" bash "$P" deepseek deepseek-v4-flash 3
_RC=$?
log "   P1-1c exit=$_RC · balance: US\$ $(_balance)"
if [ "$_RC" -ne 0 ]; then
  log "###### P1-1c stopped (rc=$_RC) — NOT continuing to P1-1a ######"; exit "$_RC"
fi

_check_balance
log "2/2 P1-1a — llama FINDs · flash WRITEs (22/63 · ~41 remaining)"
bash "$O" bash "$P" llama deepseek-v4-flash 3
log "   P1-1a exit=$? · balance: US\$ $(_balance)"
log "###### CLOUD COVERAGE COMPLETE ######"
