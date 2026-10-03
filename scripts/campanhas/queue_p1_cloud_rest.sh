#!/usr/bin/env bash
# P1 CLOUD — the remainder, after C1/C2 (which run in queue_plan_verdict.sh).
#
# Waits for the chain above to finish (via its completion marker, not just the process
# disappearing — killing the process is not the same as it having completed) and then runs: C4
# (MySQL aided-cloud redone in flash), C3 (monolithic control under the P1 regime, closing the
# C1/C2/C3 triple), the P1-1 cross-model legs (llama/mistral/deepseek-r1 FIND + flash), and a
# second C3 pass to backfill queries missed by an earlier, stale query list.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1
LOG=logs/campanhas/queue_p1_cloud_rest.log
mkdir -p logs/campanhas
log(){ echo "[$(date +%d/%m\ %H:%M:%S)] $*" | tee -a "$LOG"; }
O=scripts/campanhas/offpeak.sh
P=scripts/campanhas/p1_cloud.sh

log "###### P1 CLOUD — the rest (waiting for C1/C2 to finish) ######"
while [ ! -f .cache/.queue_c1c2.DONE ]; do sleep 300; done
log "the verdict queue is DONE (marker present) — taking over"

log "⭐ C4 — qwen FIND + flash in MySQL, n=3 · redoes the MySQL aided-cloud column"
ONLY="q1 q3 q5 q7 q9 q11 q18 q25 q27 q30 q38 q63 q67 q69 q85 q96" bash "$O" bash "$P" qwen deepseek-v4-flash 3 mysql
log "  C4 exit=$?"

while ps -eo stat,args --no-headers | grep "[r]un_matrix.py" | grep -qv "^T"; do sleep 120; done

log "⭐ C3 — monolithic (1 agent) under the P1 REGIME, n=5 · closes the triple with C1 and C2"

log "⭐ CP1 — chat×flash probe: 5 IMDb/PG queries, writer is the ONLY thing that changes"
BENCH=imdb ONLY="32a 7b 10a 1a 17f" bash "$O" bash "$P" qwen deepseek-v4-flash 3
log "  CP1 exit=$?"


log "P1-1 (a): llama FIND + flash, n=3"
bash "$O" bash "$P" llama deepseek-v4-flash 3
log "  exit=$?"
log "P1-1 (b): mistral FIND + flash, n=3"
bash "$O" bash "$P" mistral deepseek-v4-flash 3
log "  exit=$?"
log "P1-1 (c): deepseek-r1 FIND + flash, n=3"
bash "$O" bash "$P" deepseek deepseek-v4-flash 3
log "  exit=$?"


bash "$O" bash scripts/campanhas/control_monolithic.sh 5 \
   q1 q3 q5 q7 q9 q11 q18 q25 q27 q30 q38 q40 q50 q51 q63 q67 q69 q73 q81 q85 q96
log "  C3 exit=$?"

log "###### P1 CLOUD COMPLETE — only P1-4 (IMDb/PG) remains, imdb_battery chain ######"
