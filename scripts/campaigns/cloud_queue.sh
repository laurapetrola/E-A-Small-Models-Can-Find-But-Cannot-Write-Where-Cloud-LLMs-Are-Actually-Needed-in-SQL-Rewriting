#!/usr/bin/env bash
# Cloud experiment queue: runs cloud cells in priority order (headline cells before
# coverage cells) so a balance shortfall drops coverage first, never a headline result.
# Checks the DeepSeek balance before each leg and waits for the local machine to be free
# (one server, one .env — local and cloud cells never run concurrently).
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campaigns/cloud_queue.log
log(){ echo "[$(date '+%d/%m %H:%M:%S')] $*" | tee -a "$LOG"; }
O=scripts/campaigns/offpeak.sh
P=scripts/campaigns/p1_cloud.sh

_balance(){
  local k; k=$(grep -m1 '^KEY_DEEPSEEK=' .env | cut -d= -f2- | tr -d '"'"'"' ')
  curl -s --max-time 20 https://api.deepseek.com/user/balance -H "Authorization: Bearer $k" \
    | .venv/bin/python -c "import sys,json;print(json.load(sys.stdin)['balance_infos'][0]['total_balance'])" 2>/dev/null
}

_check_balance(){
  local s; s=$(_balance)
  log "   balance: US\$ ${s:-?}"
  if [ -n "${s:-}" ] && [ "$(echo "$s < 1.00" | bc -l 2>/dev/null)" = "1" ]; then
    log "BALANCE BELOW US\$ 1.00 — stopping the queue BEFORE spending. Top up and relaunch."
    exit 9
  fi
}

log "###### CLOUD QUEUE P1 — headline first (balance rule) ######"

_local_running(){
  for p in $(pgrep -f "venv/bin/python( -[^ ]+)* scripts/run_matrix" 2>/dev/null); do
    st=$(ps -o state= -p "$p" 2>/dev/null | tr -d ' ')
    [ -n "$st" ] && [ "$st" != "T" ] && return 0
  done
  return 1
}
while _local_running; do
  log "waiting for the machine (local cell running — will be frozen when the cheap window opens)"
  sleep 300
done
log "machine free (no local run_matrix running) — taking over"

_check_balance
_S_BEFORE=$(_balance)
log "1/4 C4 · TPC-DS · MySQL — aided-cloud, 16 queries x3 (HEADLINE · 3rd rung of the ladder)"
log "   balance BEFORE the leg: US\$ ${_S_BEFORE:-?}"
ONLY="q1 q3 q5 q7 q9 q11 q18 q25 q27 q30 q38 q63 q67 q69 q85 q96" \
  bash "$O" bash "$P" qwen deepseek-v4-flash 3 mysql
log "   C4 exit=$?"
_S_AFTER=$(_balance)
log "   balance AFTER: US\$ ${_S_AFTER:-?}  · spent on the leg: US\$ $(echo "${_S_BEFORE:-0} - ${_S_AFTER:-0}" | bc -l 2>/dev/null)"

_check_balance
log "2/4 R1 — IMDb/PG aided-cloud (HEADLINE · 2nd dataset column)"
BENCH=imdb bash "$O" bash "$P" qwen deepseek-v4-flash 3
log "   R1 exit=$?"

_check_balance
log "3/4 P1-1 a — llama finds · flash writes (COVERAGE)"
bash "$O" bash "$P" llama deepseek-v4-flash 3
log "   P1-1a exit=$?"

_check_balance
log "4/4 P1-1 b/c — mistral and deepseek-r1 find · flash writes (COVERAGE)"
bash "$O" bash "$P" mistral deepseek-v4-flash 3
log "   P1-1b exit=$?"
_check_balance
bash "$O" bash "$P" deepseek deepseek-v4-flash 3
log "   P1-1c exit=$?"

log "###### CLOUD QUEUE COMPLETE — machine free for LOCAL ######"
