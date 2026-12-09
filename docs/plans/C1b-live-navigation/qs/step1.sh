#!/usr/bin/env bash
# Step 1: disposable live-trial Postgres and Redis. IDs are saved; only they are torn down.
. /home/ubuntu/Documents/Grad/NU-CE27-Grad-Project/docs/plans/C1b-live-navigation/qs/prelude.sh || exit 1
name_free c1b-live-pg; name_free c1b-live-redis; port_free 55433; port_free 56380
pg=$(docker run -d --rm --name c1b-live-pg -p 127.0.0.1:55433:5432 \
  -e POSTGRES_USER=c1b -e POSTGRES_PASSWORD=c1b -e POSTGRES_DB=c1b \
  -v "$ROOT/backend/sql/schema.sql:/docker-entrypoint-initdb.d/01-schema.sql:ro" postgres:16-alpine) \
  || blocked "postgres container did not start"
echo "$pg" > "$SESSION/pg.id"
rd=$(docker run -d --rm --name c1b-live-redis -p 127.0.0.1:56380:6379 redis:7-alpine) \
  || blocked "redis container did not start"
echo "$rd" > "$SESSION/redis.id"
ready=0
for i in $(seq 1 90); do
  docker exec -e PGPASSWORD=c1b "$pg" psql -h 127.0.0.1 -U c1b -d c1b -Atqc \
    "select to_regclass('public.robots') is not null" 2>/dev/null | grep -qx t &&
  docker exec "$rd" redis-cli ping 2>/dev/null | grep -qx PONG && { ready=1; break; }
  sleep 1
done
if [ "$ready" != 1 ]; then
  docker logs "$pg" > "$SESSION/postgres.log" 2>&1; docker logs "$rd" > "$SESSION/redis.log" 2>&1
  blocked "postgres/redis not ready after 90 s (logs saved)"
fi
echo "services ready: pg=${pg:0:12} redis=${rd:0:12}"
