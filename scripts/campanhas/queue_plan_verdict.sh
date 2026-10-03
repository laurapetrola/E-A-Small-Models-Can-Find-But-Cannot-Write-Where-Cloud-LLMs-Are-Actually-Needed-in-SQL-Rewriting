#!/usr/bin/env bash
# PLAN VERDICT QUEUE — runs the IMDb/MySQL plan-ON vs plan-OFF pair, then the C1/C2 "ceiling"
# pair that isolates whether the FIND step or the WRITE step is the bottleneck for P1.
#
# A cost gate after the plan-ON leg aborts before spending on the plan-OFF leg if the writer's
# mechanical-failure rate is abnormally high, since that would mean the pair measures the writer,
# not the plan.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1
LOG=logs/campanhas/queue_plan_verdict.log
mkdir -p logs/campanhas
log(){ echo "[$(date +%d/%m\ %H:%M:%S)] $*" | tee -a "$LOG"; }
O=scripts/campanhas/offpeak.sh
I=scripts/campanhas/imdb_battery.sh

log "###### PLAN VERDICT — IMDb/MySQL pair, new composition, n=5 ######"
while pgrep -f "venv/bin/python( -[^ ]+)* scripts/run_matrix" >/dev/null; do sleep 60; done

log "leg 1/2: IMDb MySQL, plan ON"
bash "$O" bash "$I" deepseek-v4-flash mysql on 5
log "  exit=$?"
MF=$(.venv/bin/python - <<'PY'
import glob, json
from collections import Counter
c=Counter()
for f in glob.glob('.cache/suggestions_imdb_final_flash_mysql/*.json'):
    try: r=json.load(open(f))
    except Exception: continue
    if r.get('outcome'): c[r['outcome']]+=1
n=sum(c.values()); mf=c.get('mechanics_failed',0)
print(f"{mf*100//n if n else 0} {n} {mf}")
PY
)
set -- $MF
log "  leg ON: ${3:-0} mechanical failures in ${2:-0} runs (${1:-0}%) · pro/MySQL reference = 11%"
if [ "${1:-0}" -gt 25 ]; then
  log "  ⛔ STOPPING: mechanical failure ${1}% far above the reference (11%). flash does not write MySQL"
  log "     well enough for this measurement — the pair would measure the WRITER, not the PLAN."
  log "     DECISION NEEDED: redo the ON leg with v4-pro (US\$14.20 per pair) or abandon the axis."
  exit 2
fi
log "  ✅ within the reference — proceeding to the OFF leg"

log "leg 2/2: IMDb MySQL, plan OFF"
bash "$O" bash "$I" deepseek-v4-flash mysql off 5
log "  exit=$?"
log "###### PAIR COMPLETE — compare REACH and CONSISTENCY ######"

log "⭐ C1 — qwen 8B local FINDS · flash WRITES (2 agents, n=5)"
bash "$O" bash scripts/campanhas/p1_cloud.sh qwen deepseek-v4-flash 5
log "  C1 exit=$?"

log "⭐⭐ C2 — CEILING: flash FINDS and flash WRITES (2 agents, n=5)"
bash "$O" bash scripts/campanhas/p1_cloud.sh cloud deepseek-v4-flash 5
log "  C2 exit=$?"

log "###### C1+C2 COMPLETE — compare: if the CEILING ties the 8B, finding is not the wall ######"

touch .cache/.queue_plan_verdict.DONE
log "###### VERDICT QUEUE DONE ######"
