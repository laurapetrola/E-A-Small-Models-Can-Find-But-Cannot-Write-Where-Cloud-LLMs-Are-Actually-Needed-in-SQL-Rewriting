#!/usr/bin/env bash
# WARMUP-BUDGET PROBE — q38, n=5.
#
# Question: are q38's baseline timeouts in C1 the query being heavy, or warmup eating the budget
# before the timed runs even start? Only WARMUP_TIMEOUT_S changes here (180s instead of the usual
# budget); the timed runs still use 45s (executor.py:172), so no reported number changes regime —
# warmup is discarded either way. Uses a separate store so C1's own runs are not touched.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1

WRITER=deepseek-v4-flash
STORE=".cache/suggestions_probe_warmup"
LOG="logs/campanhas/probe_warmup.log"
PY=.venv/bin/python
SE="$PY scripts/campanhas/setenv.py"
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

log "###### WARMUP PROBE — q38 · n=5 · WARMUP_TIMEOUT_S=180 (timed runs stay at 45s) ######"
docker start tpcds tpcds-pg-sf1 >/dev/null 2>&1
for i in $(seq 1 30); do
  (exec 3<>/dev/tcp/127.0.0.1/5435) 2>/dev/null && (exec 4<>/dev/tcp/127.0.0.1/5437) 2>/dev/null && { exec 3>&- 4>&-; log "  databases UP"; break; }
  sleep 3
done
PW=$(docker inspect tpcds --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^POSTGRES_PASSWORD=' | cut -d= -f2)

$SE "MODEL_FAMILY=qwen-reasoning" "REASONING=on" TWO_AGENT_MODE=on RUN_ARM=aided \
   WRITER_BACKEND=cloud "FIND_BACKEND=local" "CLOUD_FIND_MODEL=${WRITER}" \
   "CLOUD_CODER_MODEL=${WRITER}" WRITER_REASONING=on \
   APPLY_HEURISTICS=off PLAN_HINTS=off HW_HINTS=off MASKING=off SCHEMA_LINKING=off \
   DISABLE_SEMANTIC_CACHE=on STRATEGY_CACHE=off ADHERENCE_GATE=off LEARNED_RULES_FILE= \
   INDEX_VALIDATION=executed \
   WARMUP_TIMEOUT_S=180 \
   DB_TYPE=postgres "DB_URI=postgresql://postgres:${PW}@localhost:5435/tpcds" \
   "VERIFY_DB_URI=postgresql://postgres:${PW}@localhost:5437/tpcds" \
   "SUGGESTION_STORE_DIR=${STORE}" "INDEX_SUGGESTION_STORE_DIR=.cache/index_probe_warmup" | tee -a "$LOG"

bash scripts/campanhas/kill_orphans.sh | tee -a "$LOG"
log "ANALYZE..."
$PY scripts/analyze_dbs.py >>"$LOG" 2>&1 && log "  ANALYZE ok" || { log "  ANALYZE FAILED"; exit 1; }
rm -f .cache/schema_cache.json
restart_server || exit 1

$PY scripts/run_matrix.py --runs 5 --resume --dirs curated heldout non-curated --only q38 >>"$LOG" 2>&1
log "###### PROBE DONE (exit $?) ######"
touch .cache/.queue_probe_warmup.DONE
