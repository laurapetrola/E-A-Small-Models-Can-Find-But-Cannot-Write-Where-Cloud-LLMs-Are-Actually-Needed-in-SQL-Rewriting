#!/usr/bin/env bash
# P1 — the cloud-FIND cells, under the P1 regime (no plan, no masking, natural reasoning).
#
#   usage:  bash scripts/campanhas/p1_cloud.sh <find> <writer> [runs]
#     find   : qwen | llama | mistral | deepseek | cloud   ("cloud" = the CEILING: cloud in FIND too)
#     writer : deepseek-v4-flash (default) | deepseek-v4-pro
#
#   e.g.:  bash scripts/campanhas/p1_cloud.sh qwen  deepseek-v4-flash 3   # aided-cloud step
#          bash scripts/campanhas/p1_cloud.sh cloud deepseek-v4-flash 3   # the CEILING
#
# Before spending any money it re-reads the live .env and aborts (exit 5) if it does not match the
# cell being requested — a stale .env from another chain writing over it is the single failure mode
# this guards against. It also waits for the machine to free up rather than aborting when busy, and
# treats a run without the `== done:` marker as NOT completed regardless of exit code.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1

FIND="${1:-qwen}"
WRITER="${2:-deepseek-v4-flash}"
RUNS="${3:-3}"
ENGINE="${4:-postgres}"
case "$ENGINE" in
  postgres|mysql) ;;
  *) echo "engine must be postgres|mysql"; exit 2 ;;
esac

case "$FIND" in
  qwen)     FAMILY=qwen-reasoning; REASON=on;  FIND_BE=local ;;
  llama)    FAMILY=llama;          REASON=off; FIND_BE=local ;;
  mistral)  FAMILY=mistral;        REASON=off; FIND_BE=local ;;
  deepseek) FAMILY=deepseek;       REASON=on;  FIND_BE=local ;;
  cloud)    FAMILY=qwen-reasoning; REASON=off; FIND_BE=cloud ;;
  *) echo "find must be qwen|llama|mistral|deepseek|cloud"; exit 2 ;;
esac

BENCH="${BENCH:-tpcds}"
SUF="_${FIND}_${WRITER##*-}"
[ "$BENCH" = imdb ] && SUF="${SUF}_imdb"
[ "$ENGINE" = mysql ] && SUF="${SUF}_mysql"
[ "$FIND" = cloud ] && SUF="_ceiling_${WRITER##*-}"
STORE=".cache/suggestions_p1cloud${SUF}"
LOG="logs/campanhas/p1cloud${SUF}.log"
PY=".venv/bin/python -u"
SE="$PY scripts/campanhas/setenv.py"
mkdir -p logs/campanhas; : > "$LOG"
log(){ echo "[$(date +%d/%m\ %H:%M:%S)] $*" | tee -a "$LOG"; }

_wait_free(){
  local n=0
  while ps -eo stat,args --no-headers | grep "[r]un_matrix.py" | grep -qv "^T"; do
    [ $((n % 10)) -eq 0 ] && log "  waiting for the machine to free up (another cell is running)... ${n}x"
    n=$((n+1)); sleep 120
  done
  [ "$n" -gt 0 ] && log "  machine free after ~$((n*2)) min of waiting"
  return 0
}
_wait_free


restart_server(){
  for p in $(ps -eo pid,args --no-headers | grep "[u]vicorn src.main:app" | awk '{print $1}'); do kill "$p" 2>/dev/null; done
  sleep 3
  nohup $PY -m uvicorn src.main:app --port 8000 >>"$LOG.server" 2>&1 &
  for i in $(seq 1 60); do ss -ltn 2>/dev/null | grep -q ':8000' && { log "  server UP"; sleep 2; return 0; }; sleep 1; done
  log "  server did not come up"; return 1
}

log "###### P1 CLOUD — FIND=${FIND}(${FIND_BE}, rea=${REASON}) · WRITE=${WRITER} · n=${RUNS} ######"
docker start tpcds tpcds-pg-sf1 >/dev/null 2>&1
for i in $(seq 1 30); do
  (exec 3<>/dev/tcp/127.0.0.1/5435) 2>/dev/null && (exec 4<>/dev/tcp/127.0.0.1/5437) 2>/dev/null && { exec 3>&- 4>&-; log "  databases UP"; break; }
  sleep 3
done
PW=$(docker inspect tpcds --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^POSTGRES_PASSWORD=' | cut -d= -f2)

if [ "$BENCH" = imdb ]; then
  if [ "$ENGINE" = mysql ]; then
    docker start imdb-mysql >/dev/null 2>&1
    DBURI="mysql+pymysql://root:mysql@localhost:3307/imdb"
  else
    docker start imdb >/dev/null 2>&1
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
  DBURI="postgresql://postgres:${PW}@localhost:5435/tpcds"
  VURI="postgresql://postgres:${PW}@localhost:5437/tpcds"
  QDIRS="curated heldout non-curated"
fi

ONLY_ARG=""
[ -n "${ONLY:-}" ] && ONLY_ARG="--only ${ONLY}"

$SE "MODEL_FAMILY=${FAMILY}" "REASONING=${REASON}" TWO_AGENT_MODE=on RUN_ARM=aided \
   WRITER_BACKEND=cloud "FIND_BACKEND=${FIND_BE}" "CLOUD_FIND_MODEL=${WRITER}" \
   "CLOUD_CODER_MODEL=${WRITER}" WRITER_REASONING=on \
   APPLY_HEURISTICS=off PLAN_HINTS=off HW_HINTS=off MASKING=off SCHEMA_LINKING=off \
   DISABLE_SEMANTIC_CACHE=on STRATEGY_CACHE=off ADHERENCE_GATE=off LEARNED_RULES_FILE= \
   INDEX_VALIDATION=executed \
   "DB_TYPE=${ENGINE}" "DB_URI=${DBURI}" "VERIFY_DB_URI=${VURI}" \
   "SUGGESTION_STORE_DIR=${STORE}" "INDEX_SUGGESTION_STORE_DIR=.cache/index_p1cloud${SUF}" | tee -a "$LOG"

bash scripts/campanhas/kill_orphans.sh | tee -a "$LOG"
log "ANALYZE..."
$PY scripts/analyze_dbs.py >>"$LOG" 2>&1 && log "  ANALYZE ok" || { log "  ANALYZE FAILED"; exit 1; }
rm -f .cache/schema_cache.json
restart_server || exit 1

_mx(){ grep -m1 "^$1=" .env | cut -d= -f2- | tr -d '"'"'"' '; }
_MX_FAM=$(_mx MODEL_FAMILY); _MX_STORE=$(_mx SUGGESTION_STORE_DIR)
_MX_URI=$(_mx DB_URI);       _MX_CODER=$(_mx CLOUD_CODER_MODEL)
_MX_ENG=postgres; case "$_MX_URI" in mysql*) _MX_ENG=mysql ;; esac
log "LIVE MATRIX: family=$_MX_FAM engine=$_MX_ENG writer=$_MX_CODER store=${_MX_STORE##*/}"
log "  expected   : family=$FAMILY engine=$ENGINE writer=$WRITER store=${STORE##*/}"
_MX_ERR=""
[ "$_MX_FAM"   = "$FAMILY" ] || _MX_ERR="$_MX_ERR family($_MX_FAM≠$FAMILY)"
[ "$_MX_ENG"   = "$ENGINE" ] || _MX_ERR="$_MX_ERR engine($_MX_ENG≠$ENGINE)"
[ "$_MX_CODER" = "$WRITER" ] || _MX_ERR="$_MX_ERR writer($_MX_CODER≠$WRITER)"
[ "$_MX_STORE" = "$STORE"  ] || _MX_ERR="$_MX_ERR store($_MX_STORE≠$STORE)"
if [ -n "$_MX_ERR" ]; then
  log "###### ⛔ WRONG MATRIX —$_MX_ERR ######"
  log "⛔ ABORTING BEFORE SPENDING. .env does not describe the requested cell — likely another"
  log "   chain wrote over it. Bring down ALL of the cloud and relaunch a SINGLE chain."
  exit 5
fi
log "✅ matrix confirmed — safe to spend"

DIRS="$QDIRS"
if [ "$(ls "${STORE}"/*.json 2>/dev/null | wc -l)" -eq 0 ]; then
  _CQ=q1; [ "$BENCH" = imdb ] && _CQ=1a
  log "canary: ONE run of ONE query ($_CQ)"
  $PY scripts/run_matrix.py --runs 1 --resume --dirs $DIRS --only $_CQ >>"$LOG" 2>&1
fi
_CANARY_IDX="--index executed"
[ "$ENGINE" = mysql ] && _CANARY_IDX="" && log "⚠️ MySQL: canary does NOT require a measured index (see header) — this cell's index is EXCLUDED from index claims"

_cout=$($PY scripts/canary_check.py "$(basename "$STORE" | sed 's/^suggestions_//')" \
      --writer "cloud:${WRITER}" --rules off --plan off $_CANARY_IDX 2>&1); _crc=$?
printf '%s\n' "$_cout" | tee -a "$LOG"
if [ "$_crc" -ne 0 ]; then
  log "ABORTING: canary rejected."; exit 1
fi
log "canary passed"

$PY scripts/run_matrix.py --runs "$RUNS" --resume --dirs $DIRS $ONLY_ARG >>"$LOG" 2>&1
_RC=$?
if [ "$_RC" -ne 0 ]; then
  log "⛔ THE CELL DID NOT COMPLETE (rc=$_RC). The chain must NOT treat it as done."
  exit "$_RC"
fi
if ! grep -q "== done:" "$LOG"; then
  log "###### ⛔ P1 CLOUD ${FIND}/${WRITER} INTERRUPTED — no '== done:'. NOT completed ######"
  exit 4
fi
log "###### P1 CLOUD ${FIND}/${WRITER} DONE (exit $_RC) ######"
