#!/usr/bin/env bash
# Step 3B of the EDBT 2027 revision (#266) — R1-R1/W2/D2: generalization with SQLStorm v1.0.
# 40 queries × n=3 × 2 arms = 240 runs (the user's decision, 04/12: n=3 keeps the project rule and
# allows reporting COVERAGE per query, comparable to P1's).
#
#   Aided-Cloud arm : FIND qwen3:8b +think (local) → WRITE deepseek-v4-flash, T=0   (= cell C1)
#   Raw arm         : qwen3:8b +think, a single agent (finds AND writes)           (= qwen raw cell)
#
# PREREQUISITES (the chain refuses without them):
#   1. Step 2 has closed ("option (b) — END" in its log) and no other chain is running;
#   2. `sqlstorm_prepare.py --db-filter` and `--emit` have already run ⇒ 40 files in queries/sqlstorm/TPCDS/
#      that match, one by one, the manifest's `selection`.
#
# ARM ORDER: Aided first. It is the only one that spends API money; a balance/key/endpoint problem
#    shows up in the first hours, not after ~20 h of Raw.
#
# The matrix guard runs BEFORE EACH ARM, reading the .env that the server will read (lesson of 04/09:
#    an orphan chain rewrote the .env and the cell was measured under the wrong matrix).
# DISCOVERY_MODE=off from the start (index axis off — correction.md §20, item 6).
# FIXED_STRATEGY must be EMPTY: Step 2 used it; if it stayed, Aided would measure the generic σ.
set -u
# 05/12 ~18:30: client timeout 2400 → 3600 s and server idleness wait in run_matrix
#    (an abandoned request kept running in parallel). See step3 §5, amendment of 05/12.
cd "$(dirname "$0")/../.."
PY=".venv/bin/python -u"
SE="$PY scripts/campaigns/setenv.py"
LOG=logs/campaigns/rev_r1_sqlstorm.log
log(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

QDIR=sqlstorm
NQ=40
RUNS=3
MANIFEST=documentation/experiments/revision_edbt27/sqlstorm_tpcds_candidates.json
STORE_AIDED=.cache/suggestions_rev_r1_sqlstorm_aided
STORE_RAW=.cache/suggestions_rev_r1_sqlstorm_raw
BALANCE_MIN=3      # US$ — below this Aided does not even start (T6 gave 0.03–0.13/run ⇒ 120 runs ≤ ~US$ 8 in the worst case)

balance(){ $PY - <<'EOF'
from dotenv import dotenv_values; import httpx
k=(dotenv_values('.env').get('KEY_DEEPSEEK') or '').strip()      # only this key, only for DeepSeek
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

# orphan queries in PG compete for CPU and destroy the measurement (23/08: 38 runs lost). The
#    old kill_orphans.sh only looks at :5435/:5436/:5437 with the container password — it does not cover :5438.
#    Nothing is killed here: it aborts and the decision is left to the user.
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

guard(){   # $1 = expected store · $2 = aided | raw
  $PY - "$1" "$2" <<'EOF'
import sys
from dotenv import dotenv_values
e=dotenv_values('.env'); store, arm = sys.argv[1], sys.argv[2]
common={"DB_TYPE":"postgres","MODEL_FAMILY":"qwen-reasoning","REASONING":"on","FIND_BACKEND":"local",
       "FULL_RESULT_CHECK":"on","DISCOVERY_MODE":"off","DISABLE_SEMANTIC_CACHE":"on","STRATEGY_CACHE":"off",
       "PLAN_HINTS":"off","HW_HINTS":"off","MASKING":"off","SCHEMA_LINKING":"off","APPLY_HEURISTICS":"off",
       "ADHERENCE_GATE":"off","LEARNED_RULES_FILE":"","FIXED_STRATEGY":"","FIXED_STRATEGY_ID":"",
       "SUGGESTION_STORE_DIR":store}
if arm=="aided":
    common.update({"TWO_AGENT_MODE":"on","RUN_ARM":"aided","WRITER_BACKEND":"cloud",
                  "CLOUD_CODER_MODEL":"deepseek-v4-flash","CLOUD_CODER_API_BASE":"https://api.deepseek.com",
                  "CLOUD_CODER_API_KEY_VAR":"KEY_DEEPSEEK","CLOUD_CODER_TEMPERATURE":"0","WRITER_REASONING":"on"})
else:
    common.update({"TWO_AGENT_MODE":"off","RUN_ARM":"raw","WRITER_BACKEND":"local"})
err=[f"{k}={(e.get(k) or '')!r}≠{v!r}" for k,v in common.items() if (e.get(k) or "").strip()!=v]
if not (e.get("DB_URI") or "").endswith(":5438/tpcds"): err.append("DB_URI is not SF20 :5438/tpcds")
if not (e.get("VERIFY_DB_URI") or "").endswith(":5437/tpcds_sf1"): err.append("VERIFY_DB_URI is not :5437/tpcds_sf1")
print("MATRIX OK" if not err else "MATRIX DIVERGES: "+"; ".join(err)); sys.exit(1 if err else 0)
EOF
}

check_queries(){   # the 40 in the folder = the 40 in `selection`, with the SAME SQL
  $PY - "$MANIFEST" "$QDIR" "$NQ" <<'EOF'
import json, glob, os, sys
man, qdir, nq = json.load(open(sys.argv[1])), sys.argv[2], int(sys.argv[3])
sel=(man.get("selection") or {}).get("queries") or []
expected={f"ss_{q['query'].removesuffix('.sql')}" for q in sel}
in_folder={os.path.basename(f)[:-5] for f in glob.glob(f"queries/{qdir}/TPCDS/*.json")}
err=[]
if len(sel)!=nq: err.append(f"selection has {len(sel)} ≠ {nq}")
if expected!=in_folder: err.append(f"folder ≠ selection (only in folder: {sorted(in_folder-expected)[:3]}, only in selection: {sorted(expected-in_folder)[:3]})")
for q in sel:
    f=f"queries/{qdir}/TPCDS/ss_{q['query'].removesuffix('.sql')}.json"
    src=open(f"external/sqlstorm/v1.0/tpcds/queries/{q['query']}").read().strip().rstrip(";").strip()
    if os.path.exists(f) and json.load(open(f))["sql"]!=src: err.append(f"{f}: SQL differs from upstream")
print(f"{len(in_folder)} queries match the manifest" if not err else "QUERIES: "+"; ".join(err))
sys.exit(1 if err else 0)
EOF
}

# ── prerequisites ───────────────────────────────────────────────────────────────────────────
if ps -eo args --no-headers | grep -E "[r]un_matrix[.]py|[r]un_fixed_strategy_arm[.]py|[r]ev_r2_d3[.]sh|[f]ila_|[q]ueue_|[p]1_cloud|[p]1_local" >/dev/null; then
  log "another chain is running — aborting BEFORE spending"; exit 3
fi
grep -q "option (b) — END" logs/campaigns/rev_r2_d3.log 2>/dev/null || { log "Step 2 has not closed — aborting"; exit 3; }
check_queries | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "ABORTING: queries"; exit 4; }

B0=$(balance); T0=$(date +%s)
log "###### R1 SQLStorm (3B) — start · ${NQ} queries × n=${RUNS} × 2 arms · balance US\$ $B0 ######"
awk -v b="$B0" -v m="$BALANCE_MIN" 'BEGIN{exit !(b+0 >= m+0)}' || { log "balance US\$ $B0 < US\$ $BALANCE_MIN — aborting"; exit 4; }

# ── AIDED-CLOUD ARM ───────────────────────────────────────────────────────────────────────
$SE MODEL_FAMILY=qwen-reasoning REASONING=on FIND_BACKEND=local TWO_AGENT_MODE=on RUN_ARM=aided \
    WRITER_BACKEND=cloud CLOUD_CODER_MODEL=deepseek-v4-flash CLOUD_CODER_API_BASE=https://api.deepseek.com \
    CLOUD_CODER_API_KEY_VAR=KEY_DEEPSEEK CLOUD_CODER_TEMPERATURE=0 WRITER_REASONING=on CLOUD_CODER_REASONING_EFFORT= \
    APPLY_HEURISTICS=off PLAN_HINTS=off HW_HINTS=off MASKING=off SCHEMA_LINKING=off \
    DISABLE_SEMANTIC_CACHE=on STRATEGY_CACHE=off ADHERENCE_GATE=off LEARNED_RULES_FILE= \
    FULL_RESULT_CHECK=on DISCOVERY_MODE=off FIXED_STRATEGY= FIXED_STRATEGY_ID= \
    "SUGGESTION_STORE_DIR=$STORE_AIDED" INDEX_SUGGESTION_STORE_DIR=.cache/index_rev_r1_sqlstorm_aided >>"$LOG"
guard "$STORE_AIDED" aided | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "ABORTING BEFORE SPENDING (Aided)"; exit 5; }
orphans | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "ABORTING: orphans in PG (Aided)"; exit 5; }
restart_server || exit 6
TA0=$(date +%s)
log "### AIDED-CLOUD ARM — ${NQ} × n=${RUNS} → $STORE_AIDED ###"
$PY scripts/run_matrix.py --runs "$RUNS" --resume --dirs "$QDIR" --benchmark tpcds --timeout 3600 >>"$LOG" 2>&1
grep -q "== done:" <(tail -5 "$LOG") || { log "AIDED INTERRUPTED — no '== done:'"; exit 7; }
BA=$(balance); log "### AIDED DONE · $(( $(date +%s)-TA0 ))s · balance US\$ $BA ###"

# ── RAW ARM ───────────────────────────────────────────────────────────────────────────────
$SE TWO_AGENT_MODE=off RUN_ARM=raw WRITER_BACKEND=local \
    "SUGGESTION_STORE_DIR=$STORE_RAW" INDEX_SUGGESTION_STORE_DIR=.cache/index_rev_r1_sqlstorm_raw >>"$LOG"
guard "$STORE_RAW" raw | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "ABORTING (Raw)"; exit 8; }
orphans | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "ABORTING: orphans in PG (Raw)"; exit 8; }
restart_server || exit 9
TR0=$(date +%s)
log "### RAW ARM — ${NQ} × n=${RUNS} → $STORE_RAW ###"
$PY scripts/run_matrix.py --runs "$RUNS" --resume --dirs "$QDIR" --benchmark tpcds --timeout 3600 >>"$LOG" 2>&1
grep -q "== done:" <(tail -5 "$LOG") || { log "RAW INTERRUPTED — no '== done:'"; exit 10; }
log "### RAW DONE · $(( $(date +%s)-TR0 ))s ###"

BF=$(balance)
log "###### R1 SQLStorm (3B) — END · $(( $(date +%s)-T0 ))s · balance US\$ $B0 → $BF ######"
