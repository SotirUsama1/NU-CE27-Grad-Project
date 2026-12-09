#!/usr/bin/env bash
# Step 8: teardown of exactly what this session started, by saved PID (checked against its command line) and
# saved container ID. Never by name. Prints WARNING for any session-named container left running.
. /home/ubuntu/Documents/Grad/NU-CE27-Grad-Project/docs/plans/C1b-live-navigation/qs/prelude.sh || exit 1
for p in worker api fleet; do
  f="$SESSION/$p.pid"; [ -f "$f" ] || continue
  pid=$(cat "$f"); args=$(ps -p "$pid" -o args= 2>/dev/null)
  case "$p:$args" in
    worker:*stores.agents.worker*|api:*"uvicorn.run('main:app'"*|fleet:*"docker run"*cyberscape-fleet*)
      kill "$pid" && echo "sent TERM to $p ($pid)";;
    *:) echo "$p ($pid) already gone";;
    *) echo "skip $p: pid $pid is not this session's process ($args)";;
  esac
done
for c in fleet pg redis; do
  f="$SESSION/$c.id"; [ -s "$f" ] || continue
  id=$(cat "$f")
  if docker inspect "$id" > /dev/null 2>&1; then
    docker stop -t 20 "$id" > /dev/null 2>&1 && echo "stopped $c (${id:0:12})"
  else
    echo "$c (${id:0:12}) already gone"
  fi
done
for p in worker api fleet; do
  f="$SESSION/$p.pid"; [ -f "$f" ] || continue
  for i in $(seq 1 20); do kill -0 "$(cat "$f")" 2>/dev/null || break; sleep 1; done
  kill -0 "$(cat "$f")" 2>/dev/null && echo "WARNING: $p ($(cat "$f")) still alive after 20 s"
done
# --rm removes a stopped container asynchronously: wait up to 15 s per saved ID before looking for leftovers.
for c in fleet pg redis; do
  f="$SESSION/$c.id"; [ -s "$f" ] || continue
  for i in $(seq 1 15); do docker inspect "$(cat "$f")" > /dev/null 2>&1 || break; sleep 1; done
  docker inspect "$(cat "$f")" > /dev/null 2>&1 && echo "WARNING: $c ($(head -c 12 "$f")) not removed after 15 s"
done
left=$(docker ps -a --format '{{.Names}}' | grep -E '^(cyberscape-fleet|c1b-live-pg|c1b-live-redis)$')
[ -n "$left" ] && echo "WARNING: session-named container(s) still present: $left (not removed by this session's IDs)"
echo "teardown done for $SESSION"
