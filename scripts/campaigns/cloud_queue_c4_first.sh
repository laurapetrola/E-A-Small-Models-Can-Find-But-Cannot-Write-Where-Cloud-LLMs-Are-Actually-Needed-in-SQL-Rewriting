#!/usr/bin/env bash
# Cloud experiment queue: C4 (headline) before coverage cells, per the balance rule.
# Waits for the machine to be free — including an orphaned offpeak.sh supervisor still
# babysitting a leg from a previous chain, since that counts as "not free" even when
# nothing is currently executing.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campaigns/cloud_queue_c4_first.log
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
    log "BALANCE BELOW US\$ 1.00 — stopping BEFORE spending. Top up and relaunch."
    exit 9
  fi
}
_busy(){
  for p in $(pgrep -f "venv/bin/python( -[^ ]+)* scripts/run_matrix" 2>/dev/null); do
    st=$(ps -o state= -p "$p" 2>/dev/null | tr -d ' ')
    [ -n "$st" ] && [ "$st" != "T" ] && return 0
  done
  pgrep -f "offpeak.sh bash scripts/campaigns/p1_cloud.sh llama" >/dev/null 2>&1 && return 0
  return 1
}

log "###### CLOUD QUEUE — C4 FIRST (headline before coverage) ######"
log "waiting for P1-1a (llama) to finish — its 11 runs have already been paid for"
while _busy; do sleep 300; done
log "machine free — taking over"

_S=$(_balance); _check_balance
log "1/3 C4 · TPC-DS · MySQL — aided-cloud, 16 queries x3 (HEADLINE · MySQL ladder)"
log "   balance BEFORE: US\$ ${_S:-?}"
ONLY="q1 q3 q5 q7 q9 q11 q18 q25 q27 q30 q38 q63 q67 q69 q85 q96" \
  bash "$O" bash "$P" qwen deepseek-v4-flash 3 mysql
log "   C4 exit=$?  · balance AFTER: US\$ $(_balance)"

_check_balance
log "2/4 I-MY · IMDb · MySQL — aided-cloud (4th QUADRANT · only MySQL cell that measures index)"
BENCH=imdb bash "$O" bash "$P" qwen deepseek-v4-flash 3 mysql
log "   I-MY exit=$?  · balance AFTER: US\$ $(_balance)"

_check_balance
log "3/4 P1-1b — mistral finds · flash writes (COVERAGE)"
bash "$O" bash "$P" mistral deepseek-v4-flash 3
log "   P1-1b exit=$?"

_check_balance
log "4/4 P1-1c — deepseek-r1 finds · flash writes (COVERAGE)"
bash "$O" bash "$P" deepseek deepseek-v4-flash 3
log "   P1-1c exit=$?"

log "###### QUEUE COMPLETE — machine free for LOCAL ######"
