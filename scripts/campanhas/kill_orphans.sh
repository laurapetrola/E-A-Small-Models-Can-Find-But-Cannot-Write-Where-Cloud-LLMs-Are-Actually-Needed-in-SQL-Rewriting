#!/usr/bin/env bash
# Kills ORPHAN queries left behind by a terminated run_matrix (PostgreSQL and MySQL). Killing the
# Python process does not kill the backend query, which otherwise keeps running and contaminates
# timing measurements for everything else sharing the database.
#
# Run this BEFORE a cell, never DURING one — it kills anything idle/orphaned past the thresholds
# below, including legitimate long-running statements from an active cell. For PostgreSQL,
# parallel workers are terminated before the leader (via leader_pid): killing the leader first
# just orphans the workers again.
set -u
PW=$(docker inspect tpcds --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null | grep '^POSTGRES_PASSWORD=' | cut -d= -f2)
total=0
for port in 5435 5437 5436; do
  (exec 3<>/dev/tcp/127.0.0.1/$port) 2>/dev/null || continue
  exec 3>&-
  for i in 1 2 3; do
    n=$(PGPASSWORD="$PW" psql -h localhost -p $port -U postgres -d postgres -tAc \
      "select count(*) from pg_stat_activity where state='active' and backend_type='client backend'
       and query not like '%pg_stat%' and now()-query_start > interval '2 minutes'" 2>/dev/null | tr -d ' ')
    [ "${n:-0}" -eq 0 ] && break
    PGPASSWORD="$PW" psql -h localhost -p $port -U postgres -d postgres -tAc \
      "select pg_terminate_backend(w.pid) from pg_stat_activity w
        where w.leader_pid in (select pid from pg_stat_activity
                                where state='active' and backend_type='client backend'
                                  and query not like '%pg_stat%'
                                  and now()-query_start > interval '2 minutes')" >/dev/null 2>&1
    sleep 1
    PGPASSWORD="$PW" psql -h localhost -p $port -U postgres -d postgres -tAc \
      "select pg_terminate_backend(pid) from pg_stat_activity where state='active'
       and backend_type='client backend' and query not like '%pg_stat%'
       and now()-query_start > interval '2 minutes'" >/dev/null 2>&1
    total=$((total+n)); sleep 3
  done
done

MYPW=$(docker inspect tpcds-mysql --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null | grep '^MYSQL_ROOT_PASSWORD=' | cut -d= -f2)
for cont in tpcds-mysql tpcds-mysql-sf1 imdb-mysql; do
  docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "$cont" || continue
  pw="$MYPW"; [ "$cont" = imdb-mysql ] && pw=mysql
  timeout 20 docker exec "$cont" mysqladmin ping -uroot -p"$pw" >/dev/null 2>&1 || continue
  ids=$(timeout 20 docker exec "$cont" mysql -uroot -p"$pw" -N -e \
    "select id from information_schema.processlist
      where command<>'Sleep' and info is not null
        and info not like '%processlist%' and time > 1800" 2>/dev/null)
  for id in $ids; do
    timeout 15 docker exec "$cont" mysql -uroot -p"$pw" -e "KILL $id;" >/dev/null 2>&1 && total=$((total+1))
  done

    idle=$(timeout 20 docker exec "$cont" mysql -uroot -p"$pw" -N -e \
      "select distinct p.id from performance_schema.metadata_locks m
         join performance_schema.threads t on t.thread_id = m.OWNER_THREAD_ID
         join information_schema.processlist p on p.id = t.processlist_id
        where m.LOCK_STATUS='GRANTED' and p.command='Sleep' and p.time > 300" 2>/dev/null)
    for id in $idle; do
      timeout 15 docker exec "$cont" mysql -uroot -p"$pw" -e "KILL $id;" >/dev/null 2>&1 \
        && { total=$((total+1)); echo "  ⚠️ $cont: IDLE session $id holding a metadata lock — terminated"; }
    done
  for db in tpcds imdb; do
    idx=$(timeout 20 docker exec "$cont" mysql -uroot -p"$pw" -N -e \
      "select distinct concat(table_name,'|',index_name) from information_schema.statistics
        where table_schema='$db' and index_name like '\_athena\_sim\_%'" 2>/dev/null)
    for pair in $idx; do
      t="${pair%%|*}"; i="${pair##*|}"
      timeout 20 docker exec "$cont" mysql -uroot -p"$pw" -e "DROP INDEX \`$i\` ON $db.\`$t\`;" >/dev/null 2>&1 \
        && echo "  ⚠️ orphaned simulation index removed: $db.$t.$i"
    done
  done
done

[ "$total" -gt 0 ] && echo "  ⚠️ $total orphan query(ies) terminated before starting the cell"
exit 0
