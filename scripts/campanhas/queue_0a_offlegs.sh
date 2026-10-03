#!/usr/bin/env bash
# Completes probe 0a (the two plan=OFF legs for q69/q28 that never ran) and then runs the 0d
# monolithic-baseline control (screening + full run). Waits for probe 0b to finish first: one
# server, one .env, never overlap. Written as a script file rather than `bash -c` so pgrep's wait
# loop does not match its own command line.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1

LOG=logs/campanhas/queue_0a_offlegs.log
mkdir -p logs/campanhas
log(){ echo "[$(date +%d/%m\ %H:%M:%S)] $*" | tee -a "$LOG"; }

log "waiting for probe 0b (flash then pro) to finish before touching the machine"
while pgrep -f "campanhas/sondas_p2.sh" >/dev/null || pgrep -f "venv/bin/python scripts/run_matrix" >/dev/null; do
  sleep 120
done
log "machine is free — running the two plan=OFF legs off-peak"

F=scripts/campanhas/final_battery.sh
bash scripts/campanhas/offpeak.sh bash "$F" deepseek-v4-flash workload postgres none on "--only q69" off
log "  q69 plan=OFF done (exit $?)"
bash scripts/campanhas/offpeak.sh bash "$F" deepseek-v4-flash fresh    postgres none on "--only q28" off
log "  q28 plan=OFF done (exit $?)"
log "0a done — 0d stage 1: monolithic screening (6 queries x3)"
bash scripts/campanhas/offpeak.sh bash scripts/campanhas/control_monolithic.sh 3
log "  0d screening exit=$?"
log "0d stage 2: FULL monolithic baseline (21 queries x5) — the paper table"
bash scripts/campanhas/offpeak.sh bash scripts/campanhas/control_monolithic.sh 5 \
     q1 q3 q7 q9 q11 q18 q25 q27 q28 q30 q38 q40 q51 q63 q69 q73 q81 q84 q85 q88 q96
log "  0d done (exit $?)"

log "###### 0a + 0d COMPLETE — compare against: q69 ON 5/5 (10.3-12.7%) · q28 ON 4/5 (44.8-48.6%) ######"
