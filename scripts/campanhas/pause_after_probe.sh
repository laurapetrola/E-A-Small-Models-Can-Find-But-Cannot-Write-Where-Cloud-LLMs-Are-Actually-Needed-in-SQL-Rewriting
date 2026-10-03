#!/usr/bin/env bash
# Waits for the parity probe to finish, then PAUSES everything — nothing relaunches on its own
# after it. Lets the user leave with the machine in a stable, understood state.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1
LOG=logs/campanhas/pause_after_probe.log
log(){ echo "[$(date +%d/%m\ %H:%M:%S)] $*" | tee -a "$LOG"; }

log "waiting for the parity probe to finish..."
while ps -eo args --no-headers | grep -q "[p]robe_hint_parity.sh"; do sleep 60; done
log "probe finished — pausing everything"

for pid in $(ps -eo pid,args --no-headers | grep -E "[q]ueue_p1_peak|[q]ueue_p1_cloud_rest|[q]ueue_plan_verdict|[p]eak_local|[o]ffpeak" | awk '{print $1}'); do
  kill -9 "$pid" 2>/dev/null
done
sleep 3
for pid in $(ps -eo pid,args --no-headers | grep "[r]un_matrix.py" | awk '{print $1}'); do kill "$pid" 2>/dev/null; done
sleep 3
log "final state:"
.venv/bin/python scripts/cell_status.py probe_hintparity_q69 2>&1 | tee -a "$LOG"
log "###### EVERYTHING PAUSED — nothing relaunches on its own ######"
