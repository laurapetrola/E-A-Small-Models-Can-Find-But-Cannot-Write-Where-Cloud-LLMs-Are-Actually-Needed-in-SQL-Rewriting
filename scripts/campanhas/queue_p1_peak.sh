#!/usr/bin/env bash
# P1 LOCAL QUEUE — runs the free local (ollama) cells during peak windows, when the cloud queue
# is paused. Zero API cost.
#
# Each item is retried up to 3 times; an interruption (rc=4 or rc=143, caused by the peak/off-peak
# freeze cycle) does not consume a retry, capped at 20 pauses. Completed items are marked under
# .cache/queue_p1_peak_steps/<id>.DONE so a restart resumes from the first pending item instead of
# redoing finished work.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1
LOG=logs/campanhas/queue_p1_peak.log
mkdir -p logs/campanhas
log(){ echo "[$(date +%d/%m\ %H:%M:%S)] $*" | tee -a "$LOG"; }

run_item(){
  local desc="$1"; shift
  local try=1 rc pausas=0
  while [ "$try" -le 3 ]; do
    log "$desc (attempt $try/3)"
    "$@" && { log "  ✅ ok"; return 0; }
    rc=$?
    if [ "$rc" -eq 4 ] || [ "$rc" -eq 143 ]; then
      pausas=$((pausas+1))
      if [ "$pausas" -gt 20 ]; then
        log "  ⛔ INTERRUPTED 20 times without finishing — something is wrong beyond window alternation. Giving up."
        return 1
      fi
      log "  ⏸️ INTERRUPTED (rc=$rc) — not a failure; attempt $try NOT consumed (pause $pausas/20)"
      sleep 60
      continue
    fi
    log "  ⚠️ item exited with an error (rc=$rc) — waiting 5 min and retrying"
    try=$((try+1))
    sleep 300
  done
  log "  ⛔ giving up after 3 attempts: $desc"
  return 1
}

STEPS=.cache/queue_p1_peak_steps
mkdir -p "$STEPS"

step(){
  local id="$1" desc="$2"; shift 2
  if [ -f "$STEPS/$id.DONE" ]; then
    log "  ⏭️  SKIPPING «$desc» — already done ($id.DONE)"
    return 0
  fi
  run_item "$desc" "$@" && touch "$STEPS/$id.DONE"
}

P=scripts/campanhas/peak_local.sh
L=scripts/campanhas/p1_local.sh

log "###### P1 LOCAL QUEUE (peak windows only) ######"
log "  items already done: $(ls "$STEPS" 2>/dev/null | wc -l) — delete $STEPS/<id>.DONE to redo"

step discovery_yield "L2 · discovery yield (dry-run, nothing is injected)" \
     bash "$P" .venv/bin/python scripts/discovery_yield_report.py --store aided

step qwen_raw_think "L3 · QWEN raw +think — does not depend on the local writer" \
     env RAWARM=raw bash "$P" bash "$L" qwen 3

step deepseek_raw_fill "L0 · CLOSE p1_deepseek_raw — 13 runs missing, 3 queries at ZERO" \
     env RAWARM=raw STORE_NAME=p1_deepseek_raw INDEX_STORE_NAME=index_p1_deepseek_raw \
     bash "$P" bash "$L" deepseek 3

step qwen_raw_fill "L0b · CLOSE p1_qwen_raw — q81 has 2 real runs, not 3" \
     env RAWARM=raw bash "$P" bash "$L" qwen 3

step qwen_aided_local_SL "SL1 · qwen aided-local WITH schema (21x5) — the ladder RUNG" \
     env SL=on bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b

step qwen_aided_local_mysql "LA · qwen aided-local on MySQL — closes the single-engine exposure" \
     env SL=on bash "$P" bash "$L" qwen 3 off qwen2.5-coder:7b "" mysql

step dsllama_raw "L8 · RAW ds-llama (TPC-DS/PG) — closes the VERTICAL panel of 5 models" \
     env RAWARM=raw bash "$P" bash "$L" deepseek-llama 3

step p10q_arm2 "W1 · ALTERNATIVE local writer: deepseek-coder:6.7b (FAMILY control)" \
     env SL=on bash "$P" bash "$L" qwen 3 off deepseek-coder:6.7b

step p10q_arm3 "W2 · ALTERNATIVE local writer: qwen3:8b WITH reasoning (isolates REASONING from SIZE)" \
     env SL=on bash "$P" bash "$L" qwen 3 off qwen3:8b on

step tpcds_mysql_raw_fill "M2b · CLOSE TPC-DS MySQL raw \`noplan\` — 17 runs missing out of 63" \
     env RAWARM=raw STORE_NAME=tpcds_mysql INDEX_STORE_NAME=index_tpcds_mysql \
     bash "$P" bash "$L" qwen 3 off "" "" mysql

step qwen_raw_topup "L0c · QWEN raw n=3 to n=5 — closes the LADDER ruler (panel keeps reading the first 3)" \
     env RAWARM=raw bash "$P" bash "$L" qwen 5

step imdb_pg_raw "I1 · IMDb/PG raw \`noplan\` — feeds rule discovery" \
     env RAWARM=raw BENCH=imdb bash "$P" bash "$L" qwen 3

step imdb_mysql_raw_noplan "I2 · IMDb/MySQL raw \`noplan\` — the cross-engine pair of I1" \
     env RAWARM=raw BENCH=imdb bash "$P" bash "$L" qwen 3 off "" "" mysql

step deepseek_aided_local "L5 · deepseek-r1 in FIND, aided-local (winning writer)" \
     bash "$P" bash "$L" deepseek 3

step qwen_aided_local_nothink "LB · qwen aided-local reasoning OFF — clean ON x OFF pair" \
     bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b "" postgres off

step llama_mysql_raw "M3 · LLAMA raw MySQL \`noplan\` — 2nd model of the engine axis (scope B)" \
     env RAWARM=raw bash "$P" bash "$L" llama 3 off "" "" mysql

step mistral_norules "L6 · contour 3rd point (a): mistral WITHOUT rules, n=3 to n=5" \
     bash "$P" bash "$L" mistral 5 off
if [ ! -s rulesets/discovered_v2.json ]; then
  log "  ⛔ SKIPPING «L7 mistral WITH rules» — rulesets/discovered_v2.json does not exist."
  log "     The cell would measure with the wrong ruleset. Extract the rules first (GPU alone)."
else
step mistral_rules "L7 · contour 3rd point (b): mistral WITH rules, n=5" \
     bash "$P" bash "$L" mistral 5 on
fi

log "###### P1 LOCAL QUEUE DONE ######"

step discovery_yield_v2 "L2b · discovery yield RE-RUN with current corpus (dry-run)" \
     bash "$P" .venv/bin/python scripts/discovery_yield_report.py --store aided

step qwen_raw_nothink "L3b · QWEN raw NOTHINK — closes the RQ3 pair" \
     env RAWARM=raw REASONING=off bash "$P" bash "$L" qwen 3

step probe_position_bias "L1b · POSITIONAL BIAS probe (inverted schema)" \
     bash "$P" bash scripts/campanhas/probe_position_bias.sh

step qwen_aided_local_L4 "L4 · qwen aided-local WITHOUT schema (21x5) — the missing side of the schema axis" \
     bash "$P" bash "$L" qwen 5 off qwen2.5-coder:7b
log "⭐ P1-0 COMPLETE — check which local writer wins BEFORE running the aided-local rungs"
