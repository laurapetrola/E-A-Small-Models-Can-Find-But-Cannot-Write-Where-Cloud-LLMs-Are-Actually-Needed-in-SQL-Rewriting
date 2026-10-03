#!/usr/bin/env bash
# RESUME THE CAMPAIGN AFTER A REBOOT — one command.
#
#   Restores infrastructure (containers, DB readiness, ollama, ANALYZE) and relaunches the local and
#   cloud queues, which already know where they stopped (--resume + .DONE markers). No data is
#   reprocessed. Running ANALYZE is essential: without it the planner is flat and the baseline stalls
#   at S=1, recording orig_ms=None and zero lands everywhere — it looks like "the model got worse"
#   when it is really missing statistics.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campanhas/resume_all.log
log(){ echo "[$(date '+%d/%m %H:%M:%S')] $*" | tee -a "$LOG"; }

log "###### RESUMING THE CAMPAIGN ######"

log "1/5 starting containers"
for c in tpcds tpcds-pg-sf1 tpcds-mysql tpcds-mysql-sf1 imdb imdb-mysql; do
  docker start "$c" >/dev/null 2>&1 && log "   ▶ $c" || log "   ⛔ failed: $c"
done

log "2/5 waiting for the databases to accept connections (up to 5 min)"
for i in $(seq 1 30); do
  ok=1
  docker exec tpcds pg_isready -q -p 5435 2>/dev/null || ok=0
  docker exec imdb  pg_isready -q 2>/dev/null || ok=0
  [ "$ok" = 1 ] && { log "   ✅ PostgreSQL ready"; break; }
  sleep 10
done
for c in tpcds-mysql imdb-mysql; do
  P=$(docker inspect "$c" --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^MYSQL_ROOT_PASSWORD=' | cut -d= -f2)
  docker exec "$c" mysqladmin -uroot -p"$P" ping >/dev/null 2>&1 && log "   ✅ $c" || log "   ⚠️ $c did not respond"
done

log "3/5 checking ollama"
curl -s --max-time 5 http://localhost:11434/api/tags >/dev/null 2>&1 \
  && log "   ✅ ollama is up" \
  || log "   ⛔ OLLAMA DOWN — the local FIND will not run. Bring it up before continuing."

log "4/5 ANALYZE on the instances (cold planner after reboot)"
.venv/bin/python scripts/analyze_dbs.py >>"$LOG" 2>&1 && log "   ✅ ANALYZE ok" || log "   ⚠️ ANALYZE failed — check before trusting timing"

log "5/5 relaunching the queues"
if pgrep -f "campanhas/fila_local_v4.sh" >/dev/null; then
  log "   ⏭️  LOCAL queue already alive"
else
  nohup bash scripts/campanhas/fila_local_v4.sh >/dev/null 2>&1 &
  log "   ▶ LOCAL queue · fila_local_v4.sh (pid $!)"
fi
log "   ⏭️  CLOUD queue: nothing pending (coverage closed on 10/09) — not relaunching"

sleep 5
if pgrep -f "campanhas/watchdog_locks.sh" >/dev/null; then
  log "6/6   ⏭️  lock watchdog already alive"
else
  nohup bash scripts/campanhas/watchdog_locks.sh >/dev/null 2>&1 &
  log "6/6   ▶ metadata lock watchdog (pid $!)"
fi

log "###### READY — check with scripts/campanhas/health_check.sh ######"
