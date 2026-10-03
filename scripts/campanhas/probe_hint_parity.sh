#!/usr/bin/env bash
# HINT PARITY PROBE — isolates whether the measured effect of the execution PLAN comes from the
# plan itself or from the wording of the hint text, by giving the plan-ON branch the plan-OFF
# branch's hint text (PROMPT_HINT_PARITY=on) on q69.
#
# usage: bash scripts/campanhas/probe_hint_parity.sh [runs]   (default 5)
#
# Outcome near plan-OFF's result -> the effect was the wording, not the plan.
# Outcome near plan-ON's result  -> the effect was the plan.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1
RUNS="${1:-5}"
STORE=".cache/suggestions_probe_hintparity_q69"
LOG="logs/campanhas/probe_hint_parity.log"
PY=.venv/bin/python
SE="$PY scripts/campanhas/setenv.py"
mkdir -p logs/campanhas; : > "$LOG"
log(){ echo "[$(date +%d/%m\ %H:%M:%S)] $*" | tee -a "$LOG"; }

if ps -eo stat,args --no-headers | grep "[r]un_matrix.py" | grep -qv "^T"; then
  log "ABORT: another cell running."; exit 1
fi

log "###### HINT PARITY PROBE — q69 · plan ON + OFF-branch hint · n=${RUNS} ######"
docker start tpcds tpcds-pg-sf1 >/dev/null 2>&1
for i in $(seq 1 30); do
  (exec 3<>/dev/tcp/127.0.0.1/5435) 2>/dev/null && (exec 4<>/dev/tcp/127.0.0.1/5437) 2>/dev/null && { exec 3>&- 4>&-; log "  databases UP"; break; }; sleep 3
done
PW=$(docker inspect tpcds --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^POSTGRES_PASSWORD=' | cut -d= -f2)

$SE MODEL_FAMILY=qwen-reasoning REASONING=off TWO_AGENT_MODE=on RUN_ARM=aided \
   WRITER_BACKEND=cloud FIND_BACKEND=local CLOUD_CODER_MODEL=deepseek-v4-flash WRITER_REASONING=on \
   APPLY_HEURISTICS=off PLAN_HINTS=on HW_HINTS=off \
   MASKING=on MASK_SCOPE=id_str SCHEMA_LINKING=on \
   PROMPT_HINT_PARITY=on \
   DISABLE_SEMANTIC_CACHE=on STRATEGY_CACHE=off ADHERENCE_GATE=off LEARNED_RULES_FILE= \
   INDEX_VALIDATION=executed \
   DB_TYPE=postgres "DB_URI=postgresql://postgres:${PW}@localhost:5435/tpcds" \
   "VERIFY_DB_URI=postgresql://postgres:${PW}@localhost:5437/tpcds" \
   "SUGGESTION_STORE_DIR=${STORE}" "INDEX_SUGGESTION_STORE_DIR=.cache/index_probe_hintparity_q69" | tee -a "$LOG"

bash scripts/campanhas/kill_orphans.sh | tee -a "$LOG"
log "ANALYZE..."
$PY scripts/analyze_dbs.py >>"$LOG" 2>&1 && log "  ANALYZE ok" || { log "  ANALYZE FAILED"; exit 1; }
rm -f .cache/schema_cache.json

for p in $(ps -eo pid,args --no-headers | grep "[u]vicorn src.main:app" | awk '{print $1}'); do kill "$p" 2>/dev/null; done
sleep 3
nohup $PY -m uvicorn src.main:app --port 8000 >>"$LOG.server" 2>&1 &
for i in $(seq 1 60); do ss -ltn 2>/dev/null | grep -q ':8000' && { log "  server UP"; sleep 2; break; }; sleep 1; done

$PY scripts/run_matrix.py --runs "$RUNS" --resume --dirs curated heldout non-curated --only q69 >>"$LOG" 2>&1
log "###### PROBE COMPLETE — compare with: plan ON 11.2% · plan OFF 51.2% ######"
