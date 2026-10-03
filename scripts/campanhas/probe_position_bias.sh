#!/usr/bin/env bash
# POSITION-BIAS PROBE — does the order of tables in the index prompt's schema block change the
# recommendation?
#
#   usage:  bash scripts/campanhas/probe_position_bias.sh
#
# Prior work (LLM4IA, CIKM'25) shows GPT-4o over-attends to the beginning/end of a schema listing
# and under-attends to the middle, picking the wrong index as a result. Our index prompt hands the
# model a schema block and asks it to choose columns from it — the same setup. The index axis is the
# negative control for the FIND/WRITE thesis, so if it is positionally biased that fragility
# contaminates the central argument.
#
# DESIGN: same queries/model/config; only SCHEMA_ORDER=reverse changes (reverses table order in the
# schema block). Same recommended columns -> no bias here (capability). Different columns -> measured
# positional bias. 5 queries, not 21: the probe is binary — if the bias shows up in 5 it exists; if
# not, 21 would not change the conclusion.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1

QUERIES="q1 q9 q18 q27 q67"
RUNS=3
PY=.venv/bin/python
SE="$PY scripts/campanhas/setenv.py"
LOG="logs/campanhas/probe_position_bias.log"
mkdir -p logs/campanhas; : > "$LOG"
log(){ echo "[$(date +%d/%m\ %H:%M:%S)] $*" | tee -a "$LOG"; }

if ps -eo args --no-headers | grep -q "[r]un_matrix.py"; then
  log "ABORT: another cell is running. One server, one .env."; exit 1
fi

restart_server(){
  for p in $(ps -eo pid,args --no-headers | grep "[u]vicorn src.main:app" | awk '{print $1}'); do kill "$p" 2>/dev/null; done
  sleep 3
  nohup $PY -m uvicorn src.main:app --port 8000 >>"$LOG.server" 2>&1 &
  for i in $(seq 1 60); do ss -ltn 2>/dev/null | grep -q ':8000' && { log "  server UP"; sleep 2; return 0; }; sleep 1; done
  log "  server did not come up"; return 1
}

docker start tpcds tpcds-pg-sf1 >/dev/null 2>&1
for i in $(seq 1 30); do
  (exec 3<>/dev/tcp/127.0.0.1/5435) 2>/dev/null && (exec 4<>/dev/tcp/127.0.0.1/5437) 2>/dev/null && { exec 3>&- 4>&-; log "  databases UP"; break; }
  sleep 3
done
PW=$(docker inspect tpcds --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^POSTGRES_PASSWORD=' | cut -d= -f2)

run_arm(){
  local order="$1" store=".cache/suggestions_posbias_$1"
  log "###### arm ${order} ######"
  $SE MODEL_FAMILY=qwen-reasoning REASONING=on TWO_AGENT_MODE=off RUN_ARM=raw \
     FIND_BACKEND=local APPLY_HEURISTICS=off PLAN_HINTS=off HW_HINTS=off MASKING=off \
     SCHEMA_LINKING=off DISABLE_SEMANTIC_CACHE=on STRATEGY_CACHE=off LEARNED_RULES_FILE= \
     INDEX_VALIDATION=executed \
     "SCHEMA_ORDER=$( [ "$order" = reverse ] && echo reverse || echo '' )" \
     DB_TYPE=postgres "DB_URI=postgresql://postgres:${PW}@localhost:5435/tpcds" \
     "VERIFY_DB_URI=postgresql://postgres:${PW}@localhost:5437/tpcds" \
     "SUGGESTION_STORE_DIR=${store}" "INDEX_SUGGESTION_STORE_DIR=.cache/index_posbias_${order}" | tee -a "$LOG"
  bash scripts/campanhas/kill_orphans.sh | tee -a "$LOG"
  restart_server || return 1
  $PY scripts/run_matrix.py --runs "$RUNS" --resume --dirs curated heldout non-curated \
      --only $QUERIES >>"$LOG" 2>&1
  log "  arm ${order} exit=$?"
}

log "###### POSITION-BIAS PROBE — ${QUERIES} · n=${RUNS} · 2 orders ######"
run_arm normal
run_arm reverse
log "###### PROBE COMPLETE — compare with scripts/compare_position_bias.py ######"
touch .cache/.probe_posbias.DONE
