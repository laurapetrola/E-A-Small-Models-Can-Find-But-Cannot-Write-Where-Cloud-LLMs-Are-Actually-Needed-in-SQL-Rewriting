#!/usr/bin/env bash
# IMDb (JOB) — the battery that was missing. Covers C+D of the P2 queue.
#
#   usage:  bash scripts/campanhas/imdb_battery.sh <writer> <postgres|mysql> <plan on|off> [runs]
#   e.g.:   bash scripts/campanhas/imdb_battery.sh deepseek-v4-flash mysql off 3
#
# IMDb has no reduced-scale instance (it is real data, not generated), so the S=1 gate compares
# directly at real scale with VERIFY pointing at the same instance — there is no SF1 fallback here.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1

WRITER="${1:-deepseek-v4-flash}"
ENGINE="${2:-mysql}"
PLAN="${3:-on}"
RUNS="${4:-3}"
case "$PLAN" in on|off) ;; *) echo "plan must be on|off"; exit 2 ;; esac

case "$ENGINE" in
  postgres) CONT=imdb;       PORT=5436; URI="postgresql://postgres:postgres@localhost:5436/imdb" ;;
  mysql)    CONT=imdb-mysql; PORT=3307; URI="mysql+pymysql://root:mysql@localhost:3307/imdb" ;;
  *) echo "engine must be postgres|mysql"; exit 2 ;;
esac
SUF="_${ENGINE}"; [ "$PLAN" = off ] && SUF="${SUF}_noplan"
STORE=".cache/suggestions_imdb_final_${WRITER##*-}${SUF}"
LOG="logs/campanhas/imdb_final_${WRITER##*-}${SUF}.log"
PY=.venv/bin/python
SE="$PY scripts/campanhas/setenv.py"
mkdir -p logs/campanhas; : > "$LOG"
log(){ echo "[$(date +%d/%m\ %H:%M:%S)] $*" | tee -a "$LOG"; }

if pgrep -f "venv/bin/python( -[^ ]+)* scripts/run_matrix" >/dev/null; then
  log "ABORT: another cell is running. One server, one .env."; exit 1
fi

restart_server(){
  for p in $(pgrep -f "uvicorn src.main:app"); do kill "$p" 2>/dev/null; done; sleep 3
  nohup $PY -m uvicorn src.main:app --port 8000 >>"$LOG.server" 2>&1 &
  for i in $(seq 1 60); do ss -ltn 2>/dev/null | grep -q ':8000' && { log "  server UP"; sleep 2; return 0; }; sleep 1; done
  log "  server did not come up"; return 1
}

log "###### IMDb ${ENGINE} · writer=${WRITER} · plan=${PLAN} · n=${RUNS} ######"
docker start "$CONT" >/dev/null 2>&1
for i in $(seq 1 30); do (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null && { exec 3>&-; log "  database UP"; break; }; sleep 3; done

$SE MODEL_FAMILY=qwen-reasoning REASONING=off TWO_AGENT_MODE=on RUN_ARM=aided \
   WRITER_BACKEND=cloud FIND_BACKEND=local APPLY_HEURISTICS=off "PLAN_HINTS=${PLAN}" HW_HINTS=off \
   MASKING=on MASK_SCOPE=id_str SCHEMA_LINKING=on \
   DISABLE_SEMANTIC_CACHE=on STRATEGY_CACHE=off ADHERENCE_GATE=off LEARNED_RULES_FILE= \
   INDEX_VALIDATION=executed WRITER_REASONING=on \
   "DB_TYPE=${ENGINE}" "DB_URI=${URI}" "VERIFY_DB_URI=${URI}" \
   "CLOUD_CODER_MODEL=${WRITER}" \
   "SUGGESTION_STORE_DIR=${STORE}" \
   "INDEX_SUGGESTION_STORE_DIR=.cache/index_imdb_final_${WRITER##*-}${SUF}" | tee -a "$LOG"

bash scripts/campanhas/kill_orphans.sh | tee -a "$LOG"
log "ANALYZE..."
$PY scripts/analyze_dbs.py >>"$LOG" 2>&1 && log "  ANALYZE ok" || log "  ⚠️ ANALYZE failed — continuing (IMDb may not need it)"
rm -f .cache/schema_cache.json

restart_server || exit 1
# Executed-index validation is PostgreSQL-only; MySQL's index numbers are ESTIMATED and not
# comparable to PostgreSQL's measured ones — declare this when reporting MySQL cells.
IDXCHECK="--index executed"
[ "$ENGINE" = mysql ] && IDXCHECK=""

DIRS="curated heldout"

if [ "$(ls "${STORE}"/*.json 2>/dev/null | wc -l)" -eq 0 ]; then
  log "canary: ONE run of ONE query (1a) to validate the configuration"
  $PY scripts/run_matrix.py --runs 1 --resume --dirs $DIRS --only 1a >>"$LOG" 2>&1
fi
_cout=$($PY scripts/canary_check.py "$(basename "$STORE" | sed 's/^suggestions_//')" \
      --writer "cloud:${WRITER}" --rules off --plan "$PLAN" $IDXCHECK 2>&1); _crc=$?
printf '%s\n' "$_cout" | tee -a "$LOG"
if [ "$_crc" -ne 0 ]; then
  log "ABORTING: canary rejected the configuration."; exit 1
fi
log "canary passed"

$PY scripts/run_matrix.py --runs "$RUNS" --resume --dirs $DIRS >>"$LOG" 2>&1
log "###### IMDb ${ENGINE} plan=${PLAN} DONE (exit $?) ######"
