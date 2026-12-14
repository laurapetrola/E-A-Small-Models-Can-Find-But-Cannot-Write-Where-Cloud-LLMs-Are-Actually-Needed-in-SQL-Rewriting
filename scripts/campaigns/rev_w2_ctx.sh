#!/usr/bin/env bash
# R2-D4 / R2(b) of the EDBT 2027 revision (#266) — control of the local writer's WINDOW in W2.
# Usage:  bash scripts/campaigns/rev_w2_ctx.sh A    (W2-16k)   ·   bash scripts/campaigns/rev_w2_ctx.sh B   (W2-4k)
#
#   Cell W2: FIND qwen3:8b +think (local, num_ctx 16384 fixed in code) → WRITE qwen3:8b +think (local),
#              SCHEMA_LINKING=on, aided-local, 21 TPC-DS queries (curated + heldout + non-curated) × n=3.
#   Arm A : LOCAL_WRITER_NUM_CTX=16384 · LOCAL_WRITER_NUM_PREDICT=12288 → .cache/suggestions_rev_w2_ctx16k
#   Arm B : LOCAL_WRITER_NUM_CTX=4096  · LOCAL_WRITER_NUM_PREDICT=12288 → .cache/suggestions_rev_w2_ctx4k
#   ⇒ the A × B pair isolates the WINDOW (same generation cap, same setup, contemporaneous).
#
# Differences from the original W2 (Sep/2026), to be declared: SF20 database `tpcds-sf20` :5438 (the original
#    used the `tpcds` container :5435, which no longer exists); `full_multiset` gate; DISCOVERY_MODE=off;
#    generation cap 12288 (the original had no cap ⇒ unbounded generation with context shift);
#    VERIFY_SAMPLE_HASH_TIMEOUT_S=120 (it was 60 ⇒ q1 always came out `unverified`); no ANALYZE (as in 3B).
# In arm B the FIND (16k) and the writer (4k) use the SAME model with a different num_ctx ⇒ Ollama
#    reloads the runner on every switch (as in the original W2). In arm A it does not reload ⇒ inference
#    LATENCY is not comparable between A and B; coverage/acceptance/outcomes are.
# Matrix guard before each arm, reading the .env that the server will read. Does not kill orphans: aborts.
set -u
cd "$(dirname "$0")/../.."
ARM="${1:-}"
case "$ARM" in
  A) CTX=16384; STORE=.cache/suggestions_rev_w2_ctx16k; IDX=.cache/index_rev_w2_ctx16k ;;
  B) CTX=4096;  STORE=.cache/suggestions_rev_w2_ctx4k;  IDX=.cache/index_rev_w2_ctx4k ;;
  *) echo "usage: $0 A|B"; exit 2 ;;
esac
NPRED=12288
RUNS=3
PY=".venv/bin/python -u"
SE="$PY scripts/campaigns/setenv.py"
LOG=logs/campaigns/rev_w2_ctx.log
log(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

restart_server(){
  for p in $(ps -eo pid,args --no-headers | awk '/[u]vicorn src.main:app/ {print $1}'); do kill "$p" 2>/dev/null; done
  for i in $(seq 1 30); do ps -eo args --no-headers | grep -q "[u]vicorn src.main:app" || break; sleep 1; done
  # uvicorn gets stuck in "Waiting for background tasks" if there is a request in flight (seen 2×) ⇒ SIGKILL
  for p in $(ps -eo pid,args --no-headers | awk '/[u]vicorn src.main:app/ {print $1}'); do kill -9 "$p" 2>/dev/null; done
  sleep 2
  nohup $PY -m uvicorn src.main:app --port 8000 >>"$LOG.server" 2>&1 &
  for i in $(seq 1 60); do ss -ltn 2>/dev/null | grep -q ':8000' && { log "  server UP"; sleep 2; return 0; }; sleep 1; done
  log "  server did not come up"; return 1
}

orphans(){ $PY - <<'EOF'
import sys
from dotenv import dotenv_values
from sqlalchemy import create_engine, text
e=dotenv_values('.env'); bad=[]
for k in ("DB_URI","VERIFY_DB_URI"):
    with create_engine(e[k]).connect() as c:
        rows=c.execute(text("select pid, now()-query_start, left(query,80) from pg_stat_activity "
                            "where state<>'idle' and pid<>pg_backend_pid() and backend_type='client backend' "
                            "and now()-query_start > interval '60 seconds'")).fetchall()
        bad += [f"{k}: pid {r[0]} for {r[1]} — {r[2]!r}" for r in rows]
print("no orphans" if not bad else "ORPHANS:\n  "+"\n  ".join(bad)); sys.exit(1 if bad else 0)
EOF
}

guard(){   # $1 store · $2 expected num_ctx
  $PY - "$1" "$2" "$NPRED" <<'EOF'
import sys
from dotenv import dotenv_values
e=dotenv_values('.env'); store, ctx, npred = sys.argv[1], sys.argv[2], sys.argv[3]
esp={"DB_TYPE":"postgres","MODEL_FAMILY":"qwen-reasoning","REASONING":"on","FIND_BACKEND":"local",
     "TWO_AGENT_MODE":"on","RUN_ARM":"aided","WRITER_BACKEND":"local","LOCAL_CODER_MODEL":"qwen3:8b",
     "WRITER_REASONING":"on","SCHEMA_LINKING":"on",
     "LOCAL_WRITER_NUM_CTX":ctx,"LOCAL_WRITER_NUM_PREDICT":npred,"VERIFY_SAMPLE_HASH_TIMEOUT_S":"120",
     "FULL_RESULT_CHECK":"on","DISCOVERY_MODE":"off","DISABLE_SEMANTIC_CACHE":"on","STRATEGY_CACHE":"off",
     "PLAN_HINTS":"off","HW_HINTS":"off","MASKING":"off","APPLY_HEURISTICS":"off","ADHERENCE_GATE":"off",
     "LEARNED_RULES_FILE":"","FIXED_STRATEGY":"","FIXED_STRATEGY_ID":"","FORMALIZER_API_BASE":"",
     "SUGGESTION_STORE_DIR":store}
err=[f"{k}={(e.get(k) or '')!r}≠{v!r}" for k,v in esp.items() if (e.get(k) or "").strip()!=v]
if not (e.get("DB_URI") or "").endswith(":5438/tpcds"): err.append("DB_URI is not SF20 :5438/tpcds")
if not (e.get("VERIFY_DB_URI") or "").endswith(":5437/tpcds_sf1"): err.append("VERIFY_DB_URI is not :5437/tpcds_sf1")
print("MATRIX OK" if not err else "MATRIX DIVERGES: "+"; ".join(err)); sys.exit(1 if err else 0)
EOF
}

# ── prerequisites ───────────────────────────────────────────────────────────────────────
if ps -eo args --no-headers | grep -E "[r]un_matrix[.]py|[r]un_fixed_strategy_arm[.]py|[r]ev_r2_d3[.]sh|[r]ev_r1_sqlstorm[.]sh|[f]ila_|[q]ueue_|[p]1_cloud|[p]1_local" >/dev/null; then
  log "another chain is running — aborting"; exit 3
fi
[ "$(ls queries/curated/TPCDS queries/heldout/TPCDS queries/non-curated/TPCDS | grep -c '[.]json$')" -eq 21 ] \
  || { log "expected 21 TPC-DS queries — aborting"; exit 3; }

$SE MODEL_FAMILY=qwen-reasoning REASONING=on FIND_BACKEND=local TWO_AGENT_MODE=on RUN_ARM=aided \
    WRITER_BACKEND=local LOCAL_CODER_MODEL=qwen3:8b WRITER_REASONING=on FORMALIZER_API_BASE= \
    "LOCAL_WRITER_NUM_CTX=$CTX" "LOCAL_WRITER_NUM_PREDICT=$NPRED" VERIFY_SAMPLE_HASH_TIMEOUT_S=120 \
    APPLY_HEURISTICS=off PLAN_HINTS=off HW_HINTS=off MASKING=off SCHEMA_LINKING=on \
    DISABLE_SEMANTIC_CACHE=on STRATEGY_CACHE=off ADHERENCE_GATE=off LEARNED_RULES_FILE= \
    FULL_RESULT_CHECK=on DISCOVERY_MODE=off FIXED_STRATEGY= FIXED_STRATEGY_ID= \
    "SUGGESTION_STORE_DIR=$STORE" "INDEX_SUGGESTION_STORE_DIR=$IDX" >>"$LOG"
guard "$STORE" "$CTX" | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "ABORTING (arm $ARM)"; exit 5; }
orphans | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "ABORTING: orphans in PG (arm $ARM)"; exit 5; }
# Do NOT delete .cache/schema_cache.json (.cache/ rule): the database is the same as in 3B (:5438), no switch.
restart_server || exit 6
T0=$(date +%s)
log "###### W2 arm $ARM — num_ctx=$CTX num_predict=$NPRED · 21 × n=$RUNS → $STORE ######"
# client timeout 7200 s: worst case ≈ 3 strategies × (FIND 450 s + 2 writer calls ~350 s + execution).
# run_matrix waits for the server to be idle before each run (an abandoned request does not run in parallel).
$PY scripts/run_matrix.py --runs "$RUNS" --resume --benchmark tpcds --timeout 7200 >>"$LOG" 2>&1
grep -q "== done:" <(tail -5 "$LOG") || { log "ARM $ARM INTERRUPTED — no '== done:'"; exit 7; }
log "###### W2 arm $ARM — END · $(( $(date +%s)-T0 ))s ######"
