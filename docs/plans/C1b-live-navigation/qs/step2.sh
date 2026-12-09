#!/usr/bin/env bash
# Step 2: effective-settings proof, then API and worker in the background. Ready only when THIS session's API
# process is alive, owns the port-8000 listener and answers /health, and both log lines and the worker line exist.
# Rehearsal only: REHEARSAL_SKIP_PORT_PRECHECK=1 skips the pre-start port check to exercise the post-start check.
. /home/ubuntu/Documents/Grad/NU-CE27-Grad-Project/docs/plans/C1b-live-navigation/qs/prelude.sh || exit 1
cd "$ROOT/backend" || die "no backend dir"
[ "${REHEARSAL_SKIP_PORT_PRECHECK:-0}" = 1 ] || port_free 8000
( . "$SESSION/env.sh" && PYTHONPATH=src python3 -c "
from helpers.config import get_settings as g; s = g()
assert s.DATABASE_URL == 'postgresql://c1b:c1b@127.0.0.1:55433/c1b', 'DATABASE_URL'
assert s.REDIS_URL == 'redis://127.0.0.1:56380/0', 'REDIS_URL'
assert s.OPENAI_API_KEY == '', 'OPENAI_API_KEY'
assert s.DISPATCH_RETRY_COOLDOWN_S == 1.0, 'cooldown'
print('effective settings OK')" ) || die "effective settings are not the scratch ones"
( . "$SESSION/env.sh" && export PYTHONPATH=src && exec nohup python3 -c \
  "from utils.logging_utils import setup_logging; setup_logging(); import uvicorn; uvicorn.run('main:app', host='127.0.0.1', port=8000)" \
) > "$SESSION/api.log" 2>&1 < /dev/null &
api=$!; echo "$api" > "$SESSION/api.pid"
( . "$SESSION/env.sh" && export PYTHONPATH=src && exec nohup python3 -m stores.agents.worker \
) > "$SESSION/worker.log" 2>&1 < /dev/null &
worker=$!; echo "$worker" > "$SESSION/worker.pid"
ok=0
for i in $(seq 1 60); do
  kill -0 "$api" 2>/dev/null || blocked "API process $api exited (port 8000 taken?): $(tail -3 "$SESSION/api.log" | tr '\n' ' ')"
  kill -0 "$worker" 2>/dev/null || blocked "worker process $worker exited: $(tail -3 "$SESSION/worker.log" | tr '\n' ' ')"
  [ "$(listener_pid 8000)" = "$api" ] &&
  curl -fsS -m 2 http://127.0.0.1:8000/health > /dev/null 2>&1 &&
  [ "$(grep -cE 'Dispatcher background tasks started|HeartbeatMonitor background task started' "$SESSION/api.log")" = 2 ] &&
  grep -q "deterministic mode" "$SESSION/worker.log" && { ok=1; break; }
  sleep 1
done
[ "$ok" = 1 ] || blocked "API/worker not ready in 60 s (port-8000 listener pid: $(listener_pid 8000), ours: $api); read api.log / worker.log"
echo "api pid $api owns :8000, worker pid $worker"
