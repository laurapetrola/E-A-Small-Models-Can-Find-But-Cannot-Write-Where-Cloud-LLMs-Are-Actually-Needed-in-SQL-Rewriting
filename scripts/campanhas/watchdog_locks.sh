#!/usr/bin/env bash
# MYSQL METADATA LOCK WATCHDOG.
#
# Guards against an idle pooled connection holding SHARED_READ on a table while simulate_index's
# CREATE/DROP INDEX waits on a table metadata lock, stalling everything behind it (ANALYZE, EXPLAIN,
# baseline SELECTs) — which shows up as `baseline timeout`, not an error, and looks like a model
# limit rather than stuck infrastructure. The kill rule is deliberately narrow, to never kill real
# work: a session is only killed if it is (a) idle (Sleep), (b) holding a GRANTED lock, and (c)
# someone is actively waiting on that lock right now.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campanhas/watchdog_locks.log
INTERVALO="${WATCHDOG_INTERVAL_S:-120}"
log(){ echo "[$(date '+%d/%m %H:%M:%S')] $*" | tee -a "$LOG"; }
log "###### LOCK WATCHDOG up (checking every ${INTERVALO}s) ######"
while true; do
  for cont in imdb-mysql tpcds-mysql tpcds-mysql-sf1; do
    docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "$cont" || continue
    pw=$(docker inspect "$cont" --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null \
         | grep '^MYSQL_ROOT_PASSWORD=' | cut -d= -f2)
    [ -z "$pw" ] && continue
    esperando=$(timeout 15 docker exec "$cont" mysql -uroot -p"$pw" -N -e \
      "select count(*) from information_schema.processlist where state like '%metadata lock%'" 2>/dev/null)
    [ "${esperando:-0}" -eq 0 ] 2>/dev/null && continue
    ids=$(timeout 15 docker exec "$cont" mysql -uroot -p"$pw" -N -e \
      "select distinct p.id from performance_schema.metadata_locks m
         join performance_schema.threads t on t.thread_id = m.OWNER_THREAD_ID
         join information_schema.processlist p on p.id = t.processlist_id
        where m.LOCK_STATUS='GRANTED' and p.command='Sleep'" 2>/dev/null)
    for id in $ids; do
      timeout 10 docker exec "$cont" mysql -uroot -p"$pw" -e "KILL $id;" >/dev/null 2>&1 \
        && log "$cont: ${esperando} waiting on lock -> killed IDLE session $id"
    done
  done
  sleep "$INTERVALO"
done
