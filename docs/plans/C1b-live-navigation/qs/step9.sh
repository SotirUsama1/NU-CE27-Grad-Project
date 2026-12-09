#!/usr/bin/env bash
# Step 9: static gates, then the full suite at the production cooldown (1.0 s, the gate). Idle machine, after
# teardown. Run with the Bash tool's run_in_background. DIAGNOSTIC_5S=1 runs the separate 5 s diagnostic instead
# (only after the 1 s gate failed on test_dispatch_skips_blocked_task_and_retries_on_release).
. /home/ubuntu/Documents/Grad/NU-CE27-Grad-Project/docs/plans/C1b-live-navigation/qs/prelude.sh || exit 1
cd "$ROOT/backend" || die "no backend dir"
export OPENAI_API_KEY=''  # constitution II: no process here may read the real key from backend/.env
if [ "${DIAGNOSTIC_5S:-0}" != 1 ]; then
  ruff check acceptance regression_tests/test_live_mission_acceptance.py || die "ruff check"
  ruff format --check acceptance regression_tests/test_live_mission_acceptance.py || die "ruff format"
  pyright src acceptance benchmarks regression_tests/test_live_mission_acceptance.py || die "pyright"
  pyright "$FEAT/review/check_run.py" "$FEAT/review/test_check_run.py" || die "pyright reviewer tool"
  python3 -m py_compile "$ROOT/Sim/ros_ws/src/warehouse_navigation/test/smoke_mixed_fleet.py" || die "py_compile smoke"
  bash -n "$ROOT/Sim/gzScripts/runFleetBridge" || die "bash -n runFleetBridge"
  ruff check --config pyproject.toml "$FEAT/review/" || die "ruff check reviewer tool"
  ruff format --check --config pyproject.toml "$FEAT/review/" || die "ruff format reviewer tool"
  python3 -m pytest -q -p no:cacheprovider "$FEAT/review/test_check_run.py" || die "reviewer tool tests"
  echo "static gates OK"
  label=1s; unset DISPATCH_RETRY_COOLDOWN_S
else
  label=5s; export DISPATCH_RETRY_COOLDOWN_S=5
fi
N=$(python3 -m pytest --collect-only -q -p no:cacheprovider regression_tests/test_live_mission_acceptance.py | grep -c '::')
[ "$N" -gt 0 ] || die "no new tests collected"
(
  set -euo pipefail
  pg=$(docker run --rm -d -p 127.0.0.1::5432 \
    -e POSTGRES_USER=ops -e POSTGRES_PASSWORD=ops -e POSTGRES_DB=ops \
    -v "$ROOT/backend/sql/schema.sql:/docker-entrypoint-initdb.d/01-schema.sql:ro" postgres:16-alpine)
  trap 'docker stop "$pg" >/dev/null' EXIT
  rd=$(docker run --rm -d -p 127.0.0.1::6379 redis:7-alpine)
  trap 'docker stop "$pg" "$rd" >/dev/null' EXIT
  export DATABASE_URL="postgresql://ops:ops@$(docker port "$pg" 5432/tcp | head -1)/ops"
  export REDIS_URL="redis://$(docker port "$rd" 6379/tcp | head -1)/0" OPENAI_API_KEY=''
  docker inspect --format '{{.Id}} {{.Image}}' "$pg" "$rd" > "$SESSION/suite-$label-service-images.txt"
  ready=0
  for attempt in {1..90}; do
    if docker exec -e PGPASSWORD=ops "$pg" psql -h 127.0.0.1 -U ops -d ops -Atqc \
         "select to_regclass('public.robots') is not null" 2>/dev/null | grep -qx t &&
       docker exec "$rd" redis-cli ping | grep -qx PONG; then ready=1; break; fi
    sleep 1
  done
  [[ $ready == 1 ]] || { echo "STOP: suite services not ready" >&2; exit 1; }
  python3 -m pytest -q -rs -p no:cacheprovider --junitxml="$SESSION/suite-$label.xml" 2>&1 | tee "$SESSION/suite-$label.log"
) || echo "suite run returned non-zero (gate below decides)"
python3 - "$SESSION/suite-$label.xml" "$N" <<'PYTEST_GATE' || die "suite gate ($label) failed"
import sys
from xml.etree import ElementTree as ET
cases = ET.parse(sys.argv[1]).findall(".//testcase")
want = 263 + int(sys.argv[2])
skips = {c.get("name") for c in cases if c.find("skipped") is not None}
bad = [f"{c.get('classname')}::{c.get('name')}" for c in cases
       if c.find("failure") is not None or c.find("error") is not None]
expected = {"test_goal_status_matches_action_msgs_if_ros_available",
            "test_catalog_shelf_box_width_matches_pick"}
print(f"collected={len(cases)} (want {want}) failed/errors={len(bad)} skipped={sorted(skips)}")
for b in bad:
    print("FAILED", b)
if len(cases) != want or skips != expected or bad:
    raise SystemExit(1)
print("suite gate passed")
PYTEST_GATE
