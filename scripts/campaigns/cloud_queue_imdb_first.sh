#!/usr/bin/env bash
# Cloud experiment queue: IMDb/MySQL first, to resolve an open question (can MySQL
# validate an index by execution at all?) before spending on the TPC-DS/MySQL headline
# cell, since the answer changes what still needs to be done.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campaigns/cloud_queue_imdb_first.log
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
log "###### CLOUD QUEUE — I-MY FIRST ######"
while _busy; do log "waiting for the machine"; sleep 300; done

_check_balance
log "1/4 I-MY · IMDb · MySQL — 13 queries x3 · ANSWERS: can MySQL measure an index by execution?"
BENCH=imdb bash "$O" bash "$P" qwen deepseek-v4-flash 3 mysql
log "   I-MY exit=$?  · balance: US\$ $(_balance)"
log "   👉 check now: .cache/index_p1cloud_qwen_flash_imdb_mysql  — any validation=executed?"

_check_balance
log "2/4 C4 · TPC-DS · MySQL — 16 queries x3 (HEADLINE · MySQL ladder)"
ONLY="q1 q3 q5 q7 q9 q11 q18 q25 q27 q30 q38 q63 q67 q69 q85 q96" \
  bash "$O" bash "$P" qwen deepseek-v4-flash 3 mysql
log "   C4 exit=$?  · balance: US\$ $(_balance)"

_check_balance
log "3/4 P1-1b — mistral finds · flash writes (COVERAGE)"
bash "$O" bash "$P" mistral deepseek-v4-flash 3
log "   P1-1b exit=$?"

_check_balance
log "4/4 P1-1c — deepseek-r1 finds · flash writes (COVERAGE)"
bash "$O" bash "$P" deepseek deepseek-v4-flash 3
log "   P1-1c exit=$?"
log "###### QUEUE COMPLETE ######"
