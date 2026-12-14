#!/usr/bin/env bash
# R2-D3 / R2-R2 (EDBT 2027 revision, #266) — option (b): Arm A (generic σ) and, IMMEDIATELY AFTER, Arm B
# (real σ from C1), in the SAME continuous window: same endpoint, same machine load, same DBMS.
#
# The matrix guard runs BEFORE EACH ARM, reading the .env that the server will read. The historical
#    root cause of wrong matrices was an orphan chain rewriting the .env — and the result COMES OUT, looks
#    valid, and is measured against the wrong cell.
set -u
cd "$(dirname "$0")/../.."
PY=".venv/bin/python -u"
SE="$PY scripts/campaigns/setenv.py"
LOG=logs/campaigns/rev_r2_d3.log
log(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

GENERIC="Analyze the input SQL query and rewrite it into a semantically equivalent query that improves execution latency on the target relational engine while preserving exact multiset results."
STORE_A=.cache/suggestions_rev_r2_uninformed_flash
STORE_B=.cache/suggestions_rev_r2_paired_c1_flash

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
     # 04/12 19:32 — index axis OFF in both arms: it ran AFTER adjudication and, on a
     #    local generation with reasoning, went past the client's 40 min ⇒ the whole run became a socket
     #    timeout and the already-adjudicated rewrite was lost. See correction.md §20.
     "DISCOVERY_MODE":"off"}
err=[f"{k}={e.get(k)!r}≠{v!r}" for k,v in esp.items() if (e.get(k) or "")!=v]
fs=(e.get("FIXED_STRATEGY") or "").strip()
if mode=="generic" and fs!=gen: err.append("FIXED_STRATEGY is not the generic one")
if mode=="none" and fs: err.append("FIXED_STRATEGY should be EMPTY in Arm B")
if not (e.get("DB_URI") or "").endswith(":5438/tpcds"): err.append("DB_URI is not SF20 :5438/tpcds")
if not (e.get("VERIFY_DB_URI") or "").endswith(":5437/tpcds_sf1"): err.append("VERIFY_DB_URI is not :5437/tpcds_sf1")
print("MATRIX OK" if not err else "MATRIX DIVERGES: "+"; ".join(err)); sys.exit(1 if err else 0)
EOF
}

# concurrent processes that may rewrite the .env
if ps -eo args --no-headers | grep -E "[r]un_matrix|[q]ueue_|[f]ila_|[p]1_cloud|[r]un_fixed_strategy" >/dev/null; then
  log "another chain is running — aborting BEFORE spending"; exit 3
fi

B0=$(balance); T0=$(date +%s)
log "###### R2-D3 option (b) — start · balance US\$ $B0 ######"

# ── ARM A — generic σ ───────────────────────────────────────────────────────────────────
$SE "FIXED_STRATEGY=$GENERIC" FIXED_STRATEGY_ID=GENERIC_BASELINE \
    "SUGGESTION_STORE_DIR=$STORE_A" INDEX_SUGGESTION_STORE_DIR=.cache/index_rev_r2_uninformed_flash >>"$LOG"
guard "$STORE_A" generic | tee -a "$LOG" || { log "ABORTING BEFORE SPENDING (Arm A)"; exit 4; }
restart_server || exit 5
TA0=$(date +%s)
log "### ARM A — 21 queries × n=3 (clean store; dry-run quarantined) ###"
$PY scripts/run_matrix.py --runs 3 --resume --dirs curated heldout non-curated >>"$LOG" 2>&1
grep -q "== done:" <(tail -5 "$LOG") || { log "ARM A INTERRUPTED — no '== done:'"; exit 6; }
BA=$(balance); log "### ARM A DONE · $(( $(date +%s)-TA0 ))s · balance US\$ $BA ###"

# ── ARM B — real σ from C1, per request ─────────────────────────────────────────────────────
$SE FIXED_STRATEGY= FIXED_STRATEGY_ID= \
    "SUGGESTION_STORE_DIR=$STORE_B" INDEX_SUGGESTION_STORE_DIR=.cache/index_rev_r2_paired_c1_flash >>"$LOG"
guard "$STORE_B" none | tee -a "$LOG" || { log "ABORTING BEFORE SPENDING (Arm B)"; exit 7; }
restart_server || exit 8
TB0=$(date +%s)
log "### ARM B — 63 pairs (q, k) with σ from C1 ###"
$PY scripts/run_fixed_strategy_arm.py >>"$LOG" 2>&1
grep -q "== done:" <(tail -5 "$LOG") || { log "ARM B INTERRUPTED — no '== done:'"; exit 9; }
BB=$(balance); log "### ARM B DONE · $(( $(date +%s)-TB0 ))s · balance US\$ $BB ###"

log "###### R2-D3 option (b) — END · $(( $(date +%s)-T0 ))s · balance US\$ $B0 → $BB ######"
