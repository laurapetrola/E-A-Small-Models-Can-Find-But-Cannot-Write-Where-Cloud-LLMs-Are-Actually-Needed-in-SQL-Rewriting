#!/usr/bin/env bash
# CLOUD QUEUE CONTINUATION — runs AFTER C4: I-MY (IMDb/MySQL, 4th quadrant), then P1-1b/P1-1c
# coverage. Waits for the C4 chain (its own orphaned tree) to finish before starting.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campaigns/cloud_queue_post_c4.log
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
  pgrep -f "p1_cloud.sh qwen deepseek-v4-flash 3 mysql" >/dev/null 2>&1 && return 0
  for p in $(pgrep -f "venv/bin/python( -[^ ]+)* scripts/run_matrix" 2>/dev/null); do
    st=$(ps -o state= -p "$p" 2>/dev/null | tr -d ' ')
    [ -n "$st" ] && [ "$st" != "T" ] && return 0
  done
  return 1
}
log "###### CONTINUATION — after C4 ######"
log "waiting for C4 to finish (its own tree)"
while _busy; do sleep 300; done
log "machine free — taking over"

_check_balance
log "1/3 I-MY · IMDb · MySQL — aided-cloud, 13 queries x3 (4th QUADRANT)"
BENCH=imdb bash "$O" bash "$P" qwen deepseek-v4-flash 3 mysql
log "   I-MY exit=$?  · balance: US\$ $(_balance)"

_check_balance
log "2/3 P1-1b — mistral FINDs · flash WRITEs (COVERAGE)"
bash "$O" bash "$P" mistral deepseek-v4-flash 3
log "   P1-1b exit=$?"

_check_balance
log "3/3 P1-1c — deepseek-r1 FINDs · flash WRITEs (COVERAGE)"
bash "$O" bash "$P" deepseek deepseek-v4-flash 3
log "   P1-1c exit=$?"
log "###### CONTINUATION COMPLETE — machine free for LOCAL ######"
