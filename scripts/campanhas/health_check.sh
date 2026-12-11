#!/usr/bin/env bash
# CAMPAIGN DIAGNOSTIC — runs in seconds, checks for the mistakes that have already cost runs:
# two run_matrix processes racing, orphaned long-running queries, duplicate queues fighting over
# the machine, the server/database containers being down, and the queue script drifting out of
# sync with the documented plan (documentation/next_steps.md).
#   usage: bash scripts/campanhas/health_check.sh
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1
ok=0; bad=0
chk(){ if [ "$2" -eq 0 ]; then echo "  OK $1"; ok=$((ok+1)); else echo "  FAIL $1 → $3"; bad=$((bad+1)); fi; }

n=$(ps -eo args --no-headers | grep -v "^/bin/bash -c\|^bash -c" | grep -c "[r]un_matrix.py" || true)
chk "run_matrix: $n (expected 0 or 1)" "$([ "${n:-0}" -le 1 ] && echo 0 || echo 1)" "TWO cells running — one's timings contaminate the other's"

PW=$(docker inspect tpcds --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null | grep '^POSTGRES_PASSWORD=' | cut -d= -f2)
orf=0
for port in 5435 5437; do
  (exec 3<>/dev/tcp/127.0.0.1/$port) 2>/dev/null || continue
  exec 3>&-
  c=$(PGPASSWORD="$PW" psql -h localhost -p $port -U postgres -d postgres -tAc \
      "select count(*) from pg_stat_activity where state='active' and backend_type='client backend'
       and query not like '%pg_stat%' and now()-query_start > interval '10 minutes'" 2>/dev/null | tr -d ' ')
  orf=$((orf+${c:-0}))
done
chk "orphan queries (>10 min): $orf" "$([ "$orf" -eq 0 ] && echo 0 || echo 1)" "run scripts/campanhas/kill_orphans.sh — they DESTROY the measurement"

for q in queue_c1c2 queue_p1_cloud_rest queue_p1_peak queue_plan_verdict; do
  c=$(ps -eo args --no-headers | grep -v "^/bin/bash -c\|^bash -c" | grep -c "[${q:0:1}]${q:1}.sh" || true)
  [ "${c:-0}" -gt 1 ] && { echo "  FAIL $q: $c instances → kill the duplicates"; bad=$((bad+1)); }
done
[ "$bad" -eq 0 ] && echo "  OK no duplicated queues" && ok=$((ok+1))

ss -ltn 2>/dev/null | grep -q ':8000' && s=0 || s=1
chk "uvicorn server on 8000" "$s" "no cell can run"
c=$(docker ps --format '{{.Names}}' | grep -cE "tpcds|imdb" || true)
chk "database containers up: $c" "$([ "${c:-0}" -ge 2 ] && echo 0 || echo 1)" "docker start tpcds tpcds-pg-sf1 ..."

Q=scripts/campanhas/queue_p1_peak.sh
N=documentation/next_steps.md
if [ -f "$Q" ] && [ -f "$N" ]; then
  falta=0
  while read -r id; do
    lbl=$(grep -m1 "^step $id " "$Q" | sed -n 's/.*" *\([A-Z][A-Z]*[0-9][0-9a-z]*\|[A-Z][A-Z]\) .*/\1/p')
    [ -z "$lbl" ] && { echo "  FAIL item «$id» does not declare a queue label in its description — invisible to this check"; falta=$((falta+1)); continue; }
    grep -q "\*\*$lbl\*\*\|| $lbl |" "$N" || { echo "  FAIL item «$id» ($lbl) is in the SCRIPT but not in next_steps"; falta=$((falta+1)); }
  done < <(grep -oP '^step \K\w+' "$Q")
  if [ "$falta" -eq 0 ]; then
    echo "  OK script queue × next_steps in sync ($(grep -c '^step ' "$Q") items)"
    ok=$((ok+1))
  else
    bad=$((bad+falta))
  fi
fi

echo
[ "$bad" -eq 0 ] && echo "  OK CAMPAIGN HEALTHY ($ok checks)" || echo "  FAIL $bad PROBLEM(S) — resolve before continuing"
exit 0
