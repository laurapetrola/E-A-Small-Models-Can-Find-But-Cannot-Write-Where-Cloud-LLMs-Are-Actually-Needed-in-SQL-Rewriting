#!/usr/bin/env bash
# Runs the C1/C2 pair that answers the P1 headline question: same writer, same window,
# same 21 queries, n=5 — the only variable is who FINDs (C1: local qwen 8B, C2: flash
# itself, the ceiling). Writes a DONE marker only on a clean exit 0 from both legs, so a
# downstream queue never mistakes an aborted cell for a completed one.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1
LOG=logs/campanhas/queue_c1c2.log
mkdir -p logs/campanhas
log(){ echo "[$(date +%d/%m\ %H:%M:%S)] $*" | tee -a "$LOG"; }
O=scripts/campanhas/offpeak.sh
P=scripts/campanhas/p1_cloud.sh

while ps -eo stat,args --no-headers | grep "[r]un_matrix.py" | grep -qv "^T"; do sleep 120; done
log "###### C1 + C2 ######"
log "⭐ C1 — qwen 8B local FINDS · flash WRITES"
bash "$O" bash "$P" qwen deepseek-v4-flash 5
C1_RC=$?
log "  C1 exit=$C1_RC"
log "⭐⭐ C2 — CEILING: flash FINDS and flash WRITES (both reason)"
bash "$O" bash "$P" cloud deepseek-v4-flash 5
C2_RC=$?
log "  C2 exit=$C2_RC"

if [ "$C1_RC" -eq 0 ] && [ "$C2_RC" -eq 0 ]; then
  log "###### C1+C2 COMPLETE (exit 0 on both) ######"
  touch .cache/.queue_c1c2.DONE
else
  log "⛔ C1+C2 did NOT complete (C1=$C1_RC · C2=$C2_RC) — marker NOT created."
  log "⛔ The next cloud queue stays WAITING, on purpose. Investigate before proceeding:"
  log "     tail logs/campanhas/p1cloud_qwen_flash.log  ·  tail logs/campanhas/p1cloud_cloud_flash.log"
  exit 1
fi
