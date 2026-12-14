#!/usr/bin/env bash
# Step 2b (EDBT 2027 revision, #266): uninformed-writer control on the headline cell P1-1b
# (mistral:7b local FIND -> deepseek-v4-flash WRITE). Same protocol as Step 2 (rev_r2_d3.sh):
#   Arm A = generic fixed σ (FIND bypassed) · Arm B = the σ recorded in P1-1b, per (query, k),
#   in one continuous window: same endpoint, same machine load, same DBMS, full_multiset gate.
#
# Arm A has the same design as Step 2 Arm A (the finder plays no part in it); it is re-run here
#    so that A and B are contemporaneous. It doubles as a replicate of Step 2 Arm A (04/12).
# MODEL_FAMILY/REASONING only reach the (bypassed) FIND and the store label; they are set to the
#    P1-1b label (mistral+nothink+nohw+noplan), as Step 2 used the C1 label.
#
# The matrix guard runs BEFORE EACH ARM, reading the .env the server will read.
set -u
cd "$(dirname "$0")/../.."
PY=".venv/bin/python -u"
SE="$PY scripts/campaigns/setenv.py"
LOG=logs/campaigns/rev_r2_d3_mistral.log
log(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

GENERIC="Analyze the input SQL query and rewrite it into a semantically equivalent query that improves execution latency on the target relational engine while preserving exact multiset results."
STORE_A=.cache/suggestions_rev_r2b_uninformed_flash
STORE_B=.cache/suggestions_rev_r2b_paired_p1_1b_flash
MANIFEST=documentation/experiments/revision_edbt27/arm_b_pairing_p1_1b.json
PROGRESS=documentation/experiments/revision_edbt27/arm_b_progress_p1_1b.jsonl

balance(){ $PY - <<'EOF'
from dotenv import dotenv_values; import httpx
k=(dotenv_values('.env').get('KEY_DEEPSEEK') or '').strip()
d=httpx.get('https://api.deepseek.com/user/balance',headers={'Authorization':'Bearer '+k},timeout=20).json()
print([b['total_balance'] for b in d['balance_infos'] if b['currency']=='USD'][0])
EOF
}

restart_server(){
  for p in $(ps -eo pid,args --no-headers | grep "[u]vicorn src.main:app" | awk '{print $1}'); do kill "$p" 2>/dev/null; done
  sleep 3
  nohup $PY -m uvicorn src.main:app --port 8000 >>"$LOG.server" 2>&1 &
  for i in $(seq 1 60); do ss -ltn 2>/dev/null | grep -q ':8000' && { log "  server UP"; sleep 2; return 0; }; sleep 1; done
  log "  server did not come up"; return 1
}

guard(){   # $1 = expected store · $2 = "generic" | "none" (expected FIXED_STRATEGY)
  $PY - "$1" "$2" "$GENERIC" <<'EOF'
import sys
from dotenv import dotenv_values
e=dotenv_values('.env'); store, mode, gen = sys.argv[1], sys.argv[2], sys.argv[3]
esp={"DB_TYPE":"postgres","WRITER_BACKEND":"cloud","CLOUD_CODER_MODEL":"deepseek-v4-flash",
     "CLOUD_CODER_API_BASE":"https://api.deepseek.com","CLOUD_CODER_API_KEY_VAR":"KEY_DEEPSEEK",
     "CLOUD_CODER_TEMPERATURE":"0","TWO_AGENT_MODE":"on","RUN_ARM":"aided","FULL_RESULT_CHECK":"on",
     "DISABLE_SEMANTIC_CACHE":"on","STRATEGY_CACHE":"off","PLAN_HINTS":"off","HW_HINTS":"off",
     "MASKING":"off","SCHEMA_LINKING":"off","APPLY_HEURISTICS":"off","SUGGESTION_STORE_DIR":store,
     "DISCOVERY_MODE":"off","FIND_BACKEND":"local","WRITER_REASONING":"on",
     "CLOUD_CODER_REASONING_EFFORT":"","LOCAL_WRITER_NUM_CTX":"","LOCAL_WRITER_NUM_PREDICT":"",
     # label of the source cell P1-1b (FIND is bypassed; these only reach the label)
     "MODEL_FAMILY":"mistral","REASONING":"off"}
err=[f"{k}={e.get(k)!r}≠{v!r}" for k,v in esp.items() if (e.get(k) or "")!=v]
fs=(e.get("FIXED_STRATEGY") or "").strip()
if mode=="generic" and fs!=gen: err.append("FIXED_STRATEGY is not the generic text")
if mode=="none" and fs: err.append("FIXED_STRATEGY must be EMPTY in Arm B")
if not (e.get("DB_URI") or "").endswith(":5438/tpcds"): err.append("DB_URI is not SF20 :5438/tpcds")
if not (e.get("VERIFY_DB_URI") or "").endswith(":5437/tpcds_sf1"): err.append("VERIFY_DB_URI is not :5437/tpcds_sf1")
print("MATRIX OK" if not err else "MATRIX DIVERGES: "+"; ".join(err)); sys.exit(1 if err else 0)
EOF
}

# concurrent processes that could rewrite the .env
if ps -eo args --no-headers | grep -E "[r]un_matrix|[q]ueue_|[f]ila_|[p]1_cloud|[r]un_fixed_strategy" >/dev/null; then
  log "another chain is running — aborting BEFORE spending"; exit 3
fi

COMMON=(WRITER_BACKEND=cloud SCHEMA_LINKING=off DISCOVERY_MODE=off FIND_BACKEND=local WRITER_REASONING=on
        CLOUD_CODER_REASONING_EFFORT= LOCAL_WRITER_NUM_CTX= LOCAL_WRITER_NUM_PREDICT=
        MODEL_FAMILY=mistral REASONING=off)

B0=$(balance); T0=$(date +%s)
log "###### Step 2b (P1-1b, mistral) — start · balance US\$ $B0 ######"

# ── ARM A — generic σ ─────────────────────────────────────────────────────────────────────
$SE "${COMMON[@]}" "FIXED_STRATEGY=$GENERIC" FIXED_STRATEGY_ID=GENERIC_BASELINE \
    "SUGGESTION_STORE_DIR=$STORE_A" INDEX_SUGGESTION_STORE_DIR=.cache/index_rev_r2b_uninformed_flash >>"$LOG"
guard "$STORE_A" generic | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "ABORTING BEFORE SPENDING (Arm A)"; exit 4; }
restart_server || exit 5
TA0=$(date +%s)
log "### ARM A — 21 queries × n=3 ###"
$PY scripts/run_matrix.py --runs 3 --resume --dirs curated heldout non-curated >>"$LOG" 2>&1
grep -q "== done:" <(tail -5 "$LOG") || { log "ARM A INTERRUPTED — no '== done:'"; exit 6; }
BA=$(balance); log "### ARM A DONE · $(( $(date +%s)-TA0 ))s · balance US\$ $BA ###"

# ── ARM B — σ recorded in P1-1b, per request ──────────────────────────────────────────────
$SE "${COMMON[@]}" FIXED_STRATEGY= FIXED_STRATEGY_ID= \
    "SUGGESTION_STORE_DIR=$STORE_B" INDEX_SUGGESTION_STORE_DIR=.cache/index_rev_r2b_paired_p1_1b_flash >>"$LOG"
guard "$STORE_B" none | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "ABORTING BEFORE SPENDING (Arm B)"; exit 7; }
restart_server || exit 8
TB0=$(date +%s)
log "### ARM B — 63 (q, k) pairs with the P1-1b σ ###"
$PY scripts/run_fixed_strategy_arm.py --manifest "$MANIFEST" --progress "$PROGRESS" --store-tag paired_p1_1b >>"$LOG" 2>&1
grep -q "== done:" <(tail -5 "$LOG") || { log "ARM B INTERRUPTED — no '== done:'"; exit 9; }
BB=$(balance); log "### ARM B DONE · $(( $(date +%s)-TB0 ))s · balance US\$ $BB ###"

log "###### Step 2b — END · $(( $(date +%s)-T0 ))s · balance US\$ $B0 → $BB ######"
