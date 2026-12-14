#!/usr/bin/env bash
# Cloud queue: closes C1/C2 out to n=5 (one missing run each) before running coverage,
# since a single query short of n=5 breaks the consistency rule exactly where it would
# be read, and the fix costs only two cheap runs.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campaigns/cloud_queue_close_n5.log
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
    log "BALANCE BELOW US\$ 1.00 — stopping BEFORE spending."; exit 9
  fi
}
_busy(){
  for p in $(pgrep -f "venv/bin/python( -[^ ]+)* scripts/run_matrix" 2>/dev/null); do
    st=$(ps -o state= -p "$p" 2>/dev/null | tr -d ' ')
    [ -n "$st" ] && [ "$st" != "T" ] && return 0
  done
  return 1
}

log "###### CLOSING C1 and C2 to n=5, then coverage ######"
log "waiting for the machine (offpeak holds the spend until the cheap window)"
while _busy; do sleep 300; done

_check_balance
log "1/4 C1 · TPC-DS/PG — close out q11 (1 run, to reach 5)"
ONLY="q11" bash "$O" bash "$P" qwen deepseek-v4-flash 5
log "   C1 exit=$? · balance: US\$ $(_balance)"

_check_balance
log "2/4 C2 · ceiling (flash finds) — close out q73 (1 run, to reach 5)"
ONLY="q73" bash "$O" bash "$P" cloud deepseek-v4-flash 5
log "   C2 exit=$? · balance: US\$ $(_balance)"

_check_balance
log "3/4 P1-1b — mistral finds · flash writes (COVERAGE · 54 runs)"
bash "$O" bash "$P" mistral deepseek-v4-flash 3
_RC=$?
log "   P1-1b exit=$_RC · balance: US\$ $(_balance)"
if [ "$_RC" -ne 0 ]; then
  log "###### P1-1b FAILED (rc=$_RC) — STOPPING to investigate ######"; exit "$_RC"
fi

_check_balance
log "4/4 P1-1c — deepseek-r1 finds · flash writes (COVERAGE · 63 runs)"
bash "$O" bash "$P" deepseek deepseek-v4-flash 3
log "   P1-1c exit=$? · balance: US\$ $(_balance)"
log "###### COMPLETE ######"
