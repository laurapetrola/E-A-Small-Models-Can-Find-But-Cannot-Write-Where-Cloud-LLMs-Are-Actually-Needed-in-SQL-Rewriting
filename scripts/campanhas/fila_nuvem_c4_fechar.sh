#!/usr/bin/env bash
# CLOUD QUEUE — closes the C4 cell (TPC-DS/MySQL) before running the cross-model coverage cells.
#
# Checks the MySQL container and the DeepSeek balance before spending, and aborts the whole chain
# if C4 fails again instead of continuing on to the coverage cells — a headline cell must never be
# left incomplete behind coverage.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campanhas/fila_nuvem_c4_fechar.log
log(){ echo "[$(date '+%d/%m %H:%M:%S')] $*" | tee -a "$LOG"; }
O=scripts/campanhas/offpeak.sh
P=scripts/campanhas/p1_cloud.sh

_saldo(){
  local k; k=$(grep -m1 '^KEY_DEEPSEEK=' .env | cut -d= -f2- | tr -d '"'"'"' ')
  curl -s --max-time 20 https://api.deepseek.com/user/balance -H "Authorization: Bearer $k" \
    | .venv/bin/python -c "import sys,json;print(json.load(sys.stdin)['balance_infos'][0]['total_balance'])" 2>/dev/null
}
_check_saldo(){
  local s; s=$(_saldo); log "   balance: US\$ ${s:-?}"
  if [ -n "${s:-}" ] && [ "$(echo "$s < 1.00" | bc -l 2>/dev/null)" = "1" ]; then
    log "⛔ BALANCE BELOW US\$1.00 — stopping BEFORE spending. Top up and relaunch."; exit 9
  fi
}
_ocupada(){
  for p in $(pgrep -f "venv/bin/python( -[^ ]+)* scripts/run_matrix" 2>/dev/null); do
    st=$(ps -o state= -p "$p" 2>/dev/null | tr -d ' ')
    [ -n "$st" ] && [ "$st" != "T" ] && return 0
  done
  return 1
}
_banco_ok(){
  local pw; pw=$(docker inspect tpcds-mysql --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null \
    | grep '^MYSQL_ROOT_PASSWORD=' | cut -d= -f2)
  docker start tpcds-mysql >/dev/null 2>&1
  local i
  for i in 1 2 3 4 5 6; do
    docker exec tpcds-mysql mysqladmin -uroot -p"$pw" ping >/dev/null 2>&1 && return 0
    sleep 10
  done
  return 1
}

log "###### CLOSING C4 (headline) before coverage ######"
while _ocupada; do log "waiting for the machine"; sleep 300; done
if _banco_ok; then log "✅ tpcds-mysql responds"; else
  log "⛔ tpcds-mysql NOT responding — aborting BEFORE spending"; exit 8
fi

_check_saldo
log "1/3 ⭐ C4 · TPC-DS · MySQL — closing q27 q63 q85 q96 (10 runs)"
ONLY="q27 q63 q85 q96" bash "$O" bash "$P" qwen deepseek-v4-flash 3 mysql
_RC=$?
log "   C4 exit=$_RC  · balance: US\$ $(_saldo)"
if [ "$_RC" -ne 0 ]; then
  log "###### ⛔ C4 FAILED AGAIN (rc=$_RC) — STOPPING ######"
  log "   Coverage does NOT run with an incomplete headline. Investigate before relaunching:"
  log "   check the tpcds-mysql container and .cache/matrix_failures.log"
  exit "$_RC"
fi

_check_saldo
log "2/3 P1-1b — mistral finds · flash writes (COVERAGE)"
bash "$O" bash "$P" mistral deepseek-v4-flash 3
log "   P1-1b exit=$?"

_check_saldo
log "3/3 P1-1c — deepseek-r1 finds · flash writes (COVERAGE)"
bash "$O" bash "$P" deepseek deepseek-v4-flash 3
log "   P1-1c exit=$?"
log "###### DONE ######"
