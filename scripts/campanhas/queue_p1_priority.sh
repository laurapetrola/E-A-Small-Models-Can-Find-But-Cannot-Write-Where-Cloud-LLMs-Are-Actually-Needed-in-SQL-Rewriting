#!/usr/bin/env bash
# Contingency queue: fires only if the IMDb/MySQL plan-ablation pair confirms the plan
# does not hold, at which point the MySQL/TPC-DS and B+B2 cells lose their purpose and
# P1 becomes the priority. Usage: nohup setsid bash scripts/campanhas/queue_p1_priority.sh
# Check the plan verdict (scripts/gen_plan_verdict.py) before launching this.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1
LOG=logs/campanhas/queue_p1_priority.log
mkdir -p logs/campanhas
log(){ echo "[$(date +%d/%m\ %H:%M:%S)] $*" | tee -a "$LOG"; }
O=scripts/campanhas/offpeak.sh

log "###### P1 PRIORITIZED — plan-verdict contingency ######"
log "⚠️ MySQL/TPC-DS and B+B2 CANCELLED (they existed only to measure the plan) — US\$ 19.38 freed"
while ps -eo stat,args --no-headers | grep "[r]un_matrix.py" | grep -qv "^T"; do sleep 120; done

log "⭐ C3 — monolithic (1 agent) in the P1 regime, n=5"
bash "$O" bash scripts/campanhas/control_monolithic.sh 5 \
   q1 q3 q7 q9 q11 q18 q25 q27 q28 q30 q38 q40 q51 q63 q69 q73 q81 q84 q85 q88 q96
log "  C3 exit=$?"

log "P1-1 (a): llama FIND + flash, n=3"
bash "$O" bash scripts/campanhas/p1_cloud.sh llama deepseek-v4-flash 3
log "  exit=$?"
log "P1-1 (b): mistral FIND + flash, n=3"
bash "$O" bash scripts/campanhas/p1_cloud.sh mistral deepseek-v4-flash 3
log "  exit=$?"
log "P1-1 (c): deepseek-r1 FIND + flash, n=3"
bash "$O" bash scripts/campanhas/p1_cloud.sh deepseek deepseek-v4-flash 3
log "  exit=$?"

log "###### CONTINGENCY COMPLETE — only P1-4 (IMDb) remains, which needs the imdb_battery chain ######"
log "     P1-4: bash scripts/campanhas/imdb_battery.sh deepseek-v4-flash postgres off 3"
