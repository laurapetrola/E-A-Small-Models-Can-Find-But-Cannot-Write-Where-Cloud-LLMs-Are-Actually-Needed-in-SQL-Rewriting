#!/usr/bin/env bash
# P1 — all-local cells (FIND and WRITE both via ollama; no cloud API, so these run free).
#
#   usage: bash scripts/campanhas/p1_local.sh <mistral|deepseek|deepseek-llama|qwen|llama> [runs] [rules] [local-coder] [coder-reasoning]
#
# Intended to run during the cloud provider's peak-price window, since these cells never call the
# API. Never run concurrently with a cloud cell: there is ONE server reading .env at startup, so
# running two cells at once means one silently inherits the other's configuration.
#
# Each model family runs in its own "natural" reasoning mode (qwen/deepseek ON, llama/mistral OFF),
# matching how each model is meant to be used per the P1 methodology.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1

FAMILY="${1:-}"
RUNS="${2:-3}"
RULES="${3:-off}"
CODER="${4:-qwen2.5-coder:7b}"
WREASON="${5:-}"
case "$FAMILY" in
  mistral)  REASON=off; FAMILY_ENV=mistral  ;;
  deepseek) REASON=on;  FAMILY_ENV=deepseek ;;
  qwen)     REASON=on;  FAMILY_ENV=qwen-reasoning ;;
  llama)    REASON=off; FAMILY_ENV=llama ;;
  deepseek-llama) REASON=on; FAMILY_ENV=deepseek-llama ;;
  *) echo "usage: $0 <mistral|deepseek|deepseek-llama|qwen|llama> [runs] [rules] [coder] [coder-reasoning]"; exit 2 ;;
esac

PY=".venv/bin/python -u"
SE="$PY scripts/campanhas/setenv.py"
SUF=""; [ "$RULES" = "on" ] && SUF="_hint"
SL="${SL:-off}"
[ "$SL" = "on" ] && SUF="${SUF}_schemalink"
case "$CODER" in
  qwen2.5-coder:7b)   SUF="${SUF}" ;;
  deepseek-coder:6.7b) SUF="${SUF}_dscoder" ;;
  qwen3:8b)           SUF="${SUF}_qwen3writer" ;;
  *)                  SUF="${SUF}_$(echo "$CODER" | tr -cs 'a-zA-Z0-9' '_')" ;;
esac
[ "$WREASON" = "on" ] && SUF="${SUF}_wthink"
[ "${BENCH:-tpcds}" = "imdb" ] && SUF="${SUF}_imdb"
STORE=".cache/suggestions_p1_${FAMILY}_aided_local${SUF}"
LOG="logs/campanhas/p1_${FAMILY}_local${SUF}.log"
mkdir -p logs/campanhas
: > "$LOG"
log(){ echo "[$(date +%d/%m\ %H:%M:%S)] $*" | tee -a "$LOG"; }

guard_no_cloud_cell(){
  local running
  running=$(ps -eo stat,args --no-headers | grep "[r]un_matrix.py" | grep -cv "^T")
  local n=0
  while [ "${running:-0}" -gt 0 ]; do
    [ $((n % 10)) -eq 0 ] && log "  waiting for the machine to free up (another non-frozen cell)... ${n}x"
    n=$((n+1)); sleep 30
    running=$(ps -eo stat,args --no-headers | grep "[r]un_matrix.py" | grep -cv "^T")
  done
  [ "$n" -gt 0 ] && log "  machine free after ~$((n/2)) min of waiting"
  if false; then
    log "ABORT: another cell is running (not frozen). One server, one .env."; return 1
  fi
  return 0
}

restart_server(){
  pkill -f "uvicorn src.main:app" 2>/dev/null; sleep 3
  nohup $PY -m uvicorn src.main:app --port 8000 >>"$LOG.server" 2>&1 &
  for i in $(seq 1 60); do ss -ltn 2>/dev/null | grep -q ':8000' && { log "  server UP"; sleep 2; return 0; }; sleep 1; done
  log "  server did not come up"; return 1
}

health(){
  docker start tpcds tpcds-pg-sf1 >/dev/null 2>&1
  for i in $(seq 1 30); do
    (exec 3<>/dev/tcp/127.0.0.1/5435) 2>/dev/null && (exec 4<>/dev/tcp/127.0.0.1/5437) 2>/dev/null && { exec 3>&- 4>&-; log "  databases UP"; return 0; }
    sleep 3
  done
  log "  databases did not come up"; return 1
}

check_models(){
  local want="$1"
  for m in "$want" "$CODER"; do
    curl -s http://localhost:11434/api/tags | grep -q "\"$m\"" || { log "  MISSING ollama model: $m"; return 1; }
  done
  log "  ollama models present ($want + $CODER)"
}

case "$FAMILY" in
  mistral)  OLLAMA_MODEL="mistral:7b-instruct" ;;
  deepseek) OLLAMA_MODEL="deepseek-r1:8b" ;;
  qwen)     OLLAMA_MODEL="qwen3:8b" ;;
  llama)    OLLAMA_MODEL="llama3.1:8b" ;;
  deepseek-llama) OLLAMA_MODEL="deepseek-r1:8b-llama-distill-q4_K_M" ;;
esac

log "###### P1 ALL-LOCAL — FIND=${FAMILY}(rea=${REASON}) · WRITE=${CODER}(rea=${WREASON:-default}) · rules=${RULES} · n=${RUNS} · no API ######"
guard_no_cloud_cell || exit 1
health || exit 1
check_models "$OLLAMA_MODEL" || exit 1

ENGINE="${6:-postgres}"
[ -n "${7:-}" ] && REASON="$7" && SUF="${SUF}_rea${7}"
case "$ENGINE" in
  postgres) CONTS="tpcds tpcds-pg-sf1" ;;
  mysql)    CONTS="tpcds-mysql tpcds-mysql-sf1"; SUF="${SUF}_mysql" ;;
  *) echo "engine must be postgres|mysql"; exit 2 ;;
esac
STORE=".cache/suggestions_p1_${FAMILY}_aided_local${SUF}"
LOG="logs/campanhas/p1_${FAMILY}_local${SUF}.log"
docker start $CONTS >/dev/null 2>&1
PGPW=$(docker inspect tpcds --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^POSTGRES_PASSWORD=' | cut -d= -f2)
if [ "${BENCH:-tpcds}" = "imdb" ]; then
  if [ "$ENGINE" = mysql ]; then
    CONTS="imdb-mysql"
    DBURI="mysql+pymysql://root:mysql@localhost:3307/imdb"
  else
    CONTS="imdb"
    DBURI="postgresql://postgres:postgres@localhost:5436/imdb"
  fi
  VURI="$DBURI"
  QDIRS="curated heldout"
elif [ "$ENGINE" = mysql ]; then
  MYPW=$(docker inspect tpcds-mysql --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^MYSQL_ROOT_PASSWORD=' | cut -d= -f2)
  DBURI="mysql+pymysql://root:${MYPW}@localhost:3308/tpcds"
  VURI="mysql+pymysql://root:${MYPW}@localhost:3309/tpcds"
  QDIRS="curated heldout non-curated"
else
  DBURI="postgresql://postgres:${PGPW}@localhost:5435/tpcds"
  VURI="postgresql://postgres:${PGPW}@localhost:5437/tpcds"
  QDIRS="curated heldout non-curated"
fi
TWO_AGENT="on"; RUN_ARM_V="aided"
if [ "${RAWARM:-}" = "raw" ]; then TWO_AGENT="off"; RUN_ARM_V="raw"; STORE="${STORE}_raw"; fi

if [ -n "${STORE_NAME:-}" ]; then STORE=".cache/suggestions_${STORE_NAME}"; fi
IDXSTORE=".cache/index_p1_${FAMILY}_aided_local${SUF}"
[ "${RAWARM:-}" = "raw" ] && IDXSTORE="${IDXSTORE}_raw"
[ -n "${INDEX_STORE_NAME:-}" ] && IDXSTORE=".cache/${INDEX_STORE_NAME}"
$SE "MODEL_FAMILY=${FAMILY_ENV}" "REASONING=${REASON}" "TWO_AGENT_MODE=${TWO_AGENT}" "RUN_ARM=${RUN_ARM_V}" \
   WRITER_BACKEND=local "LOCAL_CODER_MODEL=${CODER}" "WRITER_REASONING=${WREASON}" FIND_BACKEND=local \
   "APPLY_HEURISTICS=${RULES}" PLAN_HINTS=off HW_HINTS=off MASKING=off "SCHEMA_LINKING=${SL}" \
   DISABLE_SEMANTIC_CACHE=on STRATEGY_CACHE=off ADHERENCE_GATE=off LEARNED_RULES_FILE= \
   "DB_TYPE=${ENGINE}" "DB_URI=${DBURI}" "VERIFY_DB_URI=${VURI}" \
   "SUGGESTION_STORE_DIR=${STORE}" \
   "INDEX_SUGGESTION_STORE_DIR=${IDXSTORE}" | tee -a "$LOG"

bash scripts/campanhas/kill_orphans.sh | tee -a "$LOG"
bash scripts/campanhas/kill_orphans.sh | tee -a "$LOG"
log "ANALYZE on both instances..."
$PY scripts/analyze_dbs.py >>"$LOG" 2>&1 && log "  ANALYZE ok" || { log "  ANALYZE FAILED - aborting"; exit 1; }
rm -f .cache/schema_cache.json && log "  schema cache cleared"

log "running 21 queries x${RUNS} (resuming) -> ${STORE}"
restart_server || exit 1

_mx(){ grep -m1 "^$1=" .env | cut -d= -f2- | tr -d '"'"'"' '; }
_MX_FAM=$(_mx MODEL_FAMILY); _MX_STORE=$(_mx SUGGESTION_STORE_DIR); _MX_URI=$(_mx DB_URI)
_MX_ENG=postgres; case "$_MX_URI" in mysql*) _MX_ENG=mysql ;; esac
log "LIVE MATRIX: family=$_MX_FAM engine=$_MX_ENG store=${_MX_STORE##*/}"
log "  expected : family=$FAMILY_ENV store=${STORE##*/}"
_MX_ERR=""
[ "$_MX_FAM"   = "$FAMILY_ENV" ] || _MX_ERR="$_MX_ERR family($_MX_FAM≠$FAMILY_ENV)"
[ "$_MX_STORE" = "$STORE"      ] || _MX_ERR="$_MX_ERR store($_MX_STORE≠$STORE)"
if [ -n "$_MX_ERR" ]; then
  log "###### ⛔ WRONG MATRIX —$_MX_ERR · ABORTING BEFORE OCCUPYING THE WINDOW ######"
  exit 5
fi
log "✅ matrix confirmed"
if [ "$(ls "${STORE}"/*.json 2>/dev/null | wc -l)" -eq 0 ]; then
  log "canary: one run first to validate the configuration..."
  $PY scripts/run_matrix.py --runs 1 --resume --dirs $QDIRS >>"$LOG" 2>&1
  if [ "${RAWARM:-}" = "raw" ]; then
    _exp_writer=""
  else
    _exp_writer="local:${CODER}"
  fi
  [ "$WREASON" = "on" ]  && _exp_writer="${_exp_writer}+think"
  [ "$WREASON" = "off" ] && _exp_writer="${_exp_writer}+nothink"
_cout=$($PY scripts/canary_check.py "$(basename "$STORE" | sed 's/^suggestions_//')"         --writer "$_exp_writer" --find "$FAMILY"         --rules "$RULES" --plan off 2>&1); _crc=$?
printf '%s\n' "$_cout" | tee -a "$LOG"
if [ "$_crc" -ne 0 ]; then
    log "ABORTING: canary rejected the configuration. Fix it before spending the cell."
    exit 1
  fi
  log "canary passed — proceeding"
fi
ONLY_ARG=""
[ -n "${ONLY:-}" ] && { ONLY_ARG="--only ${ONLY}"; log "ONLY=${ONLY} — restricting the cell to these queries"; }
$PY scripts/run_matrix.py --runs "$RUNS" --resume --dirs $QDIRS $ONLY_ARG >>"$LOG" 2>&1
_RC=$?
if grep -qE "== done: 0 ok, [1-9][0-9]* failed" "$LOG"; then
  log "###### ⛔ P1 ${FAMILY} LOCAL FAILED — 0 runs OK. Do NOT treat as complete ######"
  grep -m1 "== done:" "$LOG" | tee -a "$LOG"
  exit 3
fi
if ! grep -q "== done:" "$LOG"; then
  log "###### ⛔ P1 ${FAMILY} LOCAL INTERRUPTED — no '== done:' line (rc=$_RC). Not complete ######"
  exit 4
fi
if [ "$_RC" -ne 0 ]; then
  log "###### ⛔ P1 ${FAMILY} LOCAL rc=$_RC — do NOT treat as complete ######"
  exit "$_RC"
fi
log "###### P1 ${FAMILY} LOCAL DONE (exit $_RC) ######"
log "REMINDER: restore the cloud config before resuming a cloud cell — the chains do their own setenv,"
log "          so just launch the next chain normally; do NOT hand-edit .env."
