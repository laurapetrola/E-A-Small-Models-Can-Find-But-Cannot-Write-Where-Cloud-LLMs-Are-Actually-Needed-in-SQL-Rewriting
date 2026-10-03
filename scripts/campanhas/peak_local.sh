#!/usr/bin/env bash
# PEAK SUPERVISOR — the mirror of offpeak.sh: run a FREE (all-local) command only during PEAK hours.
#
#   usage:  bash scripts/campanhas/peak_local.sh <command...>
#   e.g.:   bash scripts/campanhas/peak_local.sh bash scripts/campanhas/p1_local.sh mistral
#
# WHY
#   The provider doubles its price between 01:00-04:00 and 06:00-10:00 UTC, so the cloud cells pause
#   there (offpeak.sh). That leaves ~7h a day of idle machine. All-local cells make no API call at
#   all, so they are exactly the work that belongs in the expensive window: free, and otherwise the
#   hardware would be doing nothing.
#
#   Together the two supervisors alternate automatically: cloud off-peak, local on-peak.
#
# THE HANDOFF — why it stops EARLY
#   There is ONE server and ONE .env; the two cells cannot overlap. offpeak.sh resumes the cloud cell
#   the instant peak ends, so if the local cell were still shutting down at that moment, the cloud
#   chain would hit the "another cell is running" guard, abort, and take its supervisor down with it.
#   This one therefore yields STOP_MARGIN minutes before peak ends, leaving the machine clean.
#
# NOTE — the local supervisor also takes over the off-peak window once the cloud queues go idle, and
# always KILLS (never freezes/SIGSTOP) a child it is giving up or taking back: killing lets the
# chain's own retry logic relaunch cleanly and re-establish ownership of .env, whereas SIGSTOP leaves
# a frozen process that can wake up later still holding a now-stale config.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1
[ $# -ge 1 ] || { echo "usage: $0 <command...>"; exit 2; }

STOP_MARGIN=6
LOG="logs/campanhas/peak_$(echo "$*" | tr -cs 'a-zA-Z0-9' '_' | cut -c1-40).log"
mkdir -p logs/campanhas
log(){ echo "[$(date -u +%d/%m\ %H:%M) UTC | $(date +%H:%M) local] $*" | tee -a "$LOG"; }

usable_peak(){
  local h m t
  h=$(date -u +%-H); m=$(date -u +%-M); t=$((h*60+m))
  { [ $t -ge 60 ]  && [ $t -lt $((240-STOP_MARGIN)) ]; } || \
  { [ $t -ge 360 ] && [ $t -lt $((600-STOP_MARGIN)) ]; }
}

CHILD=""
FROZEN=""
thaw(){
  [ -n "$FROZEN" ] || return 0
  for p in $FROZEN; do kill -CONT "$p" 2>/dev/null; done
  log "thawed the cloud cell (pid$FROZEN)"
  FROZEN=""
}
stop_child(){
  [ -n "$CHILD" ] || return 0
  kill -- -"$CHILD" 2>/dev/null || kill "$CHILD" 2>/dev/null
  sleep 5
  for p in $(pgrep -f "venv/bin/python( -[^ ]+)* scripts/run_matrix"); do kill "$p" 2>/dev/null; done
  CHILD=""
}
trap 'log "interrupted — stopping child"; stop_child; thaw; exit 130' INT TERM

log "###### PEAK SUPERVISOR (free/local work) ###### cmd: $*"
while true; do
  nossos_run_matrix(){
    [ -z "${CHILD:-}" ] && return 0
    for p in $(pgrep -f "venv/bin/python( -[^ ]+)* scripts/run_matrix" 2>/dev/null); do
      a="$p"
      while [ -n "$a" ] && [ "$a" -gt 1 ] 2>/dev/null; do
        [ "$a" = "$CHILD" ] && { echo "$p"; break; }
        a=$(ps -o ppid= -p "$a" 2>/dev/null | tr -d ' ')
      done
    done
  }

  cloud_queues_alive(){
    pgrep -f "campanhas/queue_c1c2.sh" >/dev/null 2>&1 && return 0
    pgrep -f "campanhas/queue_p1_cloud_rest.sh" >/dev/null 2>&1 && return 0
    pgrep -f "campanhas/offpeak.sh" >/dev/null 2>&1 && return 0
    pgrep -f "campanhas/fila_nuvem" >/dev/null 2>&1 && return 0
    return 1
  }
  if ! usable_peak; then
    if [ -n "$CHILD" ]; then
      kill -0 "$CHILD" 2>/dev/null || { CHILD=""; }
      if cloud_queues_alive; then
        log "off-peak + cloud queue waiting -> YIELDING the machine (killing local; --resume will resume)"
        stop_child
        sleep 120; continue
      fi
      for p in $(nossos_run_matrix); do kill -CONT "$p" 2>/dev/null; done
      sleep 120; continue
    fi
    if cloud_queues_alive; then
      thaw; sleep 300; continue
    fi
    thaw
    log "off-peak and cloud queues are DONE -> occupying the idle window with local work"
    setsid "$@" >>"$LOG.cmd" 2>&1 & CHILD=$!
    sleep 120
    if ! kill -0 "$CHILD" 2>/dev/null; then
      wait "$CHILD" 2>/dev/null; rc=$?
      [ "$rc" -eq 0 ] && { log "###### free cell COMPLETED (idle window) ######"; thaw; exit 0; }
      log "###### free cell EXITED with status $rc (idle window) — stopping supervisor ######"; thaw; exit "$rc"
    fi
    continue
  fi
  for p in $(nossos_run_matrix); do
    if [ "$(ps -o state= -p "$p" 2>/dev/null | tr -d ' ')" = "T" ]; then
      kill -CONT "$p" 2>/dev/null && log "peak -> THAWED local (pid $p)"
    fi
  done
  if [ -z "$CHILD" ]; then
    FROZEN=""
    for p in $(pgrep -f "venv/bin/python( -[^ ]+)* scripts/run_matrix"); do
      kill "$p" 2>/dev/null && log "peak -> KILLED the cloud cell (pid $p) — offpeak will relaunch with --resume"
    done
    log "peak -> (re)starting the free cell"
    setsid "$@" >>"$LOG.cmd" 2>&1 &
    CHILD=$!
  fi
  if ! kill -0 "$CHILD" 2>/dev/null; then
    wait "$CHILD" 2>/dev/null; rc=$?
    [ "$rc" -eq 0 ] && { log "###### free cell COMPLETED ######"; thaw; exit 0; }
    log "###### free cell EXITED with status $rc — stopping supervisor ######"; thaw; exit "$rc"
  fi
  sleep 60
done
