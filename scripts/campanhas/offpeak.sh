#!/usr/bin/env bash
# OFF-PEAK SUPERVISOR — run a campaign command only while the provider's off-peak rate applies.
#
#   usage: bash scripts/campanhas/offpeak.sh <command...>
#
# Peak (UTC) is 01:00-04:00 and 06:00-10:00, when DeepSeek charges double; everything else is
# off-peak. The supervisor kills the inner command when peak starts and relaunches it when peak
# ends — safe only because every campaign command is RESUMABLE (run_matrix --resume). Never wrap a
# non-resumable command with this.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1
[ $# -ge 1 ] || { echo "usage: $0 <command...>"; exit 2; }

LOG="logs/campanhas/offpeak_$(echo "$*" | tr -cs 'a-zA-Z0-9' '_' | cut -c1-60).log"
mkdir -p logs/campanhas
log(){ echo "[$(date -u +%d/%m\ %H:%M) UTC | $(date +%H:%M) local] $*" | tee -a "$LOG"; }

is_peak(){
  local h; h=$(date -u +%-H)
  { [ "$h" -ge 1 ] && [ "$h" -lt 4 ]; } || { [ "$h" -ge 6 ] && [ "$h" -lt 10 ]; }
}

CHILD=""
stop_child(){
  [ -n "$CHILD" ] || return 0
  kill -- -"$CHILD" 2>/dev/null || kill "$CHILD" 2>/dev/null
  sleep 5
  pkill -f "scripts/run_matrix.py" 2>/dev/null
  CHILD=""
}
trap 'log "supervisor interrupted — stopping child"; stop_child; exit 130' INT TERM

log "###### OFF-PEAK SUPERVISOR ###### cmd: $*"
while true; do
  if is_peak; then
    if [ -n "$CHILD" ]; then log "PEAK started -> pausing (progress is kept; --resume continues)"; stop_child; fi
    sleep 300
    continue
  fi
  if [ -z "$CHILD" ]; then
    log "off-peak -> (re)starting"
    setsid "$@" >>"$LOG.cmd" 2>&1 &
    CHILD=$!
  fi
  if ! kill -0 "$CHILD" 2>/dev/null; then
    wait "$CHILD" 2>/dev/null; rc=$?
    if [ "$rc" -eq 0 ]; then
      log "###### command COMPLETED during off-peak ######"; exit 0
    fi
    log "###### command EXITED with status $rc — NOT treating as completed ######"
    log "     (most likely the guard: another cell is running. Supervisor stops; nothing was lost.)"
    exit "$rc"
  fi
  sleep 60
done
