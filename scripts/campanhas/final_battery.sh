#!/usr/bin/env bash
# Runs the FINAL BATTERY cell: the canonical architecture re-measured with the corrected
# masking (fixed in masking.extend_mask_map, which closed a schema-linking identifier leak).
#
# Usage: bash scripts/campanhas/final_battery.sh <writer-model> <workload|fresh> [engine] [ruleset] [on|off] [extra args] [plan on|off]
#   e.g.: bash scripts/campanhas/final_battery.sh deepseek-v4-pro workload
#         bash scripts/campanhas/final_battery.sh deepseek-v4-pro fresh mysql
#
# Only one cell may run at a time (one server, one .env) — the script refuses to start
# otherwise. It gates on a masking proof (no real identifiers leak) before spending compute.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1

WRITER="${1:-}"
BATTERY="${2:-}"
ENGINE="${3:-postgres}"
RULESET="${4:-}"
WREASON="${5:-on}"
EXTRA="${6:-}"
PLAN="${7:-on}"
case "$PLAN" in
  on|off) ;;
  *) echo "plan must be on or off"; exit 2 ;;
esac
case "$BATTERY" in
  workload) DIRS="curated heldout non-curated"; NQ=21 ;;
  fresh)    DIRS="heldout_op2";                 NQ=11 ;;
  *) echo "usage: $0 <writer-model> <workload|fresh> [postgres|mysql]"; exit 2 ;;
esac
case "$ENGINE" in
  postgres) CONTAINERS="tpcds tpcds-pg-sf1"; PORT=5435; VPORT=5437; SUFFIX="" ;;
  mysql)    CONTAINERS="tpcds-mysql tpcds-mysql-sf1"; PORT=3308; VPORT=3309; SUFFIX="_mysql" ;;
  *) echo "engine must be postgres or mysql"; exit 2 ;;
esac
[ -n "$WRITER" ] || { echo "usage: $0 <writer-model> <workload|fresh> [postgres|mysql]"; exit 2; }

PY=.venv/bin/python
SE="$PY scripts/campanhas/setenv.py"
TAG="${WRITER##*-}"

APPLY_RULES=on
if [ "$RULESET" = "none" ]; then
  APPLY_RULES=off; RULESET=""; SUFFIX="${SUFFIX}_norules"
elif [ -n "$RULESET" ]; then
  [ -f "$RULESET" ] || { echo "ruleset not found: $RULESET"; exit 2; }
  SUFFIX="${SUFFIX}_handrules"
fi

case "$WREASON" in
  on)  ;;
  off) SUFFIX="${SUFFIX}_nothink" ;;
  *) echo "writer reasoning must be on or off"; exit 2 ;;
esac
[ "$PLAN" = off ] && SUFFIX="${SUFFIX}_noplan"
STORE=".cache/suggestions_final_${BATTERY}_${TAG}${SUFFIX}"
LOG="logs/campanhas/final_${BATTERY}_${TAG}${SUFFIX}.log"
mkdir -p logs/campanhas
: > "$LOG"
log(){ echo "[$(date +%d/%m\ %H:%M:%S)] $*" | tee -a "$LOG"; }

restart_server(){
  pkill -f "uvicorn src.main:app" 2>/dev/null; sleep 3
  nohup $PY -m uvicorn src.main:app --port 8000 >>"$LOG.server" 2>&1 &
  for i in $(seq 1 60); do ss -ltn 2>/dev/null | grep -q ':8000' && { log "  server UP (masking fix loaded)"; sleep 2; return 0; }; sleep 1; done
  log "  server did not come up"; return 1
}

health(){
  docker start $CONTAINERS >/dev/null 2>&1
  for i in $(seq 1 40); do
    (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null && (exec 4<>/dev/tcp/127.0.0.1/$VPORT) 2>/dev/null && { exec 3>&- 4>&-; log "  databases UP ($ENGINE $PORT/$VPORT)"; return 0; }
    sleep 3
  done
  log "  databases did not come up ($ENGINE)"; return 1
}

masking_gate(){
  $PY - <<'PYEOF' 2>&1 | tee -a "$LOG"
import glob, json, re, sys
sys.path.insert(0, ".")
from dotenv import load_dotenv
load_dotenv(".env")
from src.pipeline import masking as M
from src.pipeline.backends import get_backend
if not hasattr(M, "extend_mask_map"):
    print("  MASKING GATE: FAIL — extend_mask_map missing (pre-fix code)"); sys.exit(1)
b = get_backend(); d = b.sqlglot_dialect()
seen, worst = set(), 0
for p in sorted(glob.glob(".cache/suggestions_system_pro_tpcds_pg/*.json")):
    r = json.load(open(p)); h = r.get("query_hash")
    if not h or h in seen or not r.get("raw_sql"): continue
    seen.add(h)
    sql = r["raw_sql"]
    mm = M.build_mask_map(sql, dialect=d)
    try: sch = b.relevant_schema_block(sql)
    except Exception: continue
    M.extend_mask_map(mm, M.identifiers_in_schema_block(sch))
    payload = M.mask_text(sch, mm) + "\n" + M.mask_sql(sql, mm, dialect=d)
    worst = max(worst, len(set(re.findall(r"\b[a-z]{1,4}_[a-z_]{3,}\b", payload))))
    if len(seen) >= 8: break
print(f"  MASKING GATE: {len(seen)} payloads checked, worst-case real identifiers = {worst}")
sys.exit(0 if worst == 0 else 1)
PYEOF
  return ${PIPESTATUS[0]}
}

preflight(){
  $PY - "$1" <<'PYEOF' 2>&1 | tee -a "$LOG"
import os,sys
from openai import OpenAI
model=sys.argv[1]
key=os.popen("grep '^KEY_DEEPSEEK' .env | cut -d= -f2").read().strip()
c=OpenAI(api_key=key, base_url="https://api.deepseek.com")
try:
    r=c.chat.completions.create(model=model,messages=[{"role":"user","content":"Return ONLY SQL: select 1"}],temperature=0,max_tokens=400)
    ok=bool((r.choices[0].message.content or "").strip())
    print(f"  preflight {model}:", "OK" if ok else "EMPTY - check balance"); sys.exit(0 if ok else 1)
except Exception as e:
    print(f"  preflight {model} FAILED:", str(e)[:120]); sys.exit(1)
PYEOF
  return ${PIPESTATUS[0]}
}

if pgrep -f "scripts/run_matrix.py" >/dev/null; then
  log "ABORT: another cell is already running (one server, one .env — never overlap)"; exit 1
fi

log "###### FINAL BATTERY — ${BATTERY} (${NQ}q x5) · engine=${ENGINE} · writer=${WRITER} · rules=${RULESET:-$([ "$APPLY_RULES" = off ] && echo NONE || echo discovered)} · plan=${PLAN} · writer-reasoning=${WREASON} · masking FIXED ######"
health || exit 1
log "masking gate (proves the leak is closed on real payloads)..."
masking_gate || { log "ABORTING: masking still leaks — do NOT spend the run"; exit 1; }
log "preflight..."; preflight "$WRITER" || { log "aborting: writer unavailable"; exit 1; }

if [ "$ENGINE" = "postgres" ]; then
  PW=$(docker inspect tpcds --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^POSTGRES_PASSWORD=' | cut -d= -f2)
  URI="postgresql://postgres:${PW}@localhost:${PORT}/tpcds"
  VURI="postgresql://postgres:${PW}@localhost:${VPORT}/tpcds"
else
  PW=$(docker inspect tpcds-mysql --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^MYSQL_ROOT_PASSWORD=' | cut -d= -f2)
  URI="mysql+pymysql://root:${PW}@localhost:${PORT}/tpcds"
  VURI="mysql+pymysql://root:${PW}@localhost:${VPORT}/tpcds"
fi
$SE MODEL_FAMILY=qwen-reasoning REASONING=off TWO_AGENT_MODE=on RUN_ARM=aided \
   WRITER_BACKEND=cloud FIND_BACKEND=local "APPLY_HEURISTICS=${APPLY_RULES}" "PLAN_HINTS=${PLAN}" HW_HINTS=off \
   MASKING=on MASK_SCOPE=id_str SCHEMA_LINKING=on \
   DISABLE_SEMANTIC_CACHE=on STRATEGY_CACHE=off ADHERENCE_GATE=off "LEARNED_RULES_FILE=${RULESET}" \
   INDEX_VALIDATION=executed \
   "WRITER_REASONING=${WREASON}" \
   "DB_TYPE=${ENGINE}" "DB_URI=${URI}" "VERIFY_DB_URI=${VURI}" \
   "CLOUD_CODER_MODEL=${WRITER}" \
   "SUGGESTION_STORE_DIR=${STORE}" \
   "INDEX_SUGGESTION_STORE_DIR=.cache/index_final_${BATTERY}_${TAG}${SUFFIX}" | tee -a "$LOG"

bash scripts/campanhas/kill_orphans.sh | tee -a "$LOG"
log "ANALYZE on both instances (planner statistics)..."
$PY scripts/analyze_dbs.py >>"$LOG" 2>&1 && log "  ANALYZE ok" || { log "  ANALYZE FAILED - aborting"; exit 1; }
rm -f .cache/schema_cache.json && log "  schema cache cleared"

log "running ${NQ} queries x5 (resuming) -> ${STORE}"
restart_server || exit 1
CANARY_ARGS="--writer cloud:${WRITER} --rules $([ "$APPLY_RULES" = on ] && echo on || echo off) --plan ${PLAN} --index executed"
if [ "$(ls "${STORE}"/*.json 2>/dev/null | wc -l)" -eq 0 ]; then
  log "canary: running ONE query first to validate the configuration..."
  $PY scripts/run_matrix.py --runs 1 --resume --dirs $DIRS $EXTRA >>"$LOG" 2>&1
else
  log "canary: store already has runs — checking they match THIS configuration before resuming"
fi
_cout=$($PY scripts/canary_check.py "$(basename "$STORE" | sed 's/^suggestions_//')" $CANARY_ARGS 2>&1); _crc=$?
printf '%s\n' "$_cout" | tee -a "$LOG"
if [ "$_crc" -ne 0 ]; then
  log "ABORTING: the canary rejected the configuration. Fix it before spending the cell."
  exit 1
fi
log "canary passed — proceeding with the full cell"
$PY scripts/run_matrix.py --runs 5 --resume --dirs $DIRS $EXTRA >>"$LOG" 2>&1
log "###### FINAL ${BATTERY} DONE (exit $?) ######"
log "next: individual doc (canonical template + the fidelity section) and the PAIRED comparison"
log "      against the pre-fix cell of the SAME writer — that pair measures what the privacy fix cost."
