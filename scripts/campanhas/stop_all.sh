#!/usr/bin/env bash
# SAFE STOP — the only correct way to interrupt the campaign.
#
# Order matters: the QUEUES are killed first (otherwise they relaunch the cell just killed), then
# run_matrix, then orphaned queries left in the database. Resuming requires relaunching BOTH
# supervisors (cloud offpeak.sh and local peak_local.sh) — they alternate on their own and never
# collide — which is why this script prints the resume commands at the end.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1
echo "1/3 · stopping the queues..."
for pid in $(ps -eo pid,args --no-headers | grep -E "[q]ueue_[a-z0-9_]*\.sh|[p]eak_local\.sh|[o]ffpeak\.sh" | awk '{print $1}'); do
  kill -9 "$pid" 2>/dev/null
done
sleep 2
echo "2/3 · stopping the cells..."
for pid in $(ps -eo pid,args --no-headers | grep -E "[p]1_local\.sh|[p]1_cloud\.sh|[i]mdb_battery\.sh|[f]inal_battery\.sh|[c]ontrol_monolithic\.sh" | awk '{print $1}'); do
  kill -9 "$pid" 2>/dev/null
done
sleep 1
for pid in $(ps -eo pid,args --no-headers | grep "[r]un_matrix.py" | awk '{print $1}'); do kill "$pid" 2>/dev/null; done
sleep 4
echo "3/3 · cleaning up orphaned queries in the database..."
bash scripts/campanhas/kill_orphans.sh
echo
bash scripts/campanhas/health_check.sh

cat <<'RESUME'

═══ TO RESUME — launch BOTH (they alternate on their own, never collide) ═══

  ☁️  cloud (runs OUTSIDE peak):
      setsid --fork bash scripts/campanhas/queue_c1c2.sh >/dev/null 2>&1 &

  🌙  local (runs DURING peak, it's free):
      setsid --fork bash scripts/campanhas/queue_p1_peak.sh >/dev/null 2>&1 &

  Peak = 01:00-04:00 and 06:00-10:00 UTC (22:00-01:00 and 03:00-07:00 local).
  Outside peak DeepSeek costs HALF, and 96% of the bill is output tokens.
  Each supervisor waits for its window: launching both now is safe and is the correct state.

  Check after launching:  bash scripts/campanhas/health_check.sh
RESUME
