#!/usr/bin/env bash
# C2b gate: static checks, catalog drift, full suite on disposable Postgres/Redis (never 5432/6379), gated count.
set -u
ROOT=/home/ubuntu/Documents/Grad/NU-CE27-Grad-Project; FEAT=$ROOT/docs/plans/C2b-box-grounding; OUT=$FEAT/runs
SUITE=${SUITE:-suite}  # output name: suite (22117bd) or suite-followup
die() { echo "GATE FAIL: $*" >&2; exit 1; }
cd "$ROOT/backend" || die "no backend"
export OPENAI_API_KEY=''
NEW="src/helpers/box_catalog.py benchmarks/box_feasibility.py scripts/build_box_catalog.py regression_tests/test_box_requirements.py regression_tests/test_box_catalog.py regression_tests/test_c2b_followup.py"
CHANGED="src/helpers/config.py src/stores/agents/interpretation.py src/stores/agents/execution.py src/stores/agents/dag_recovery.py src/stores/agents/prompts.py src/helpers/fleet.py src/controllers/RobotController.py"
ruff check --config pyproject.toml --extend-ignore N999 $NEW $CHANGED src/stores/agents/validator.py benchmarks/metrics.py || die "ruff check"
ruff format --check --config pyproject.toml $NEW $CHANGED src/models/TaskModel.py || die "ruff format"
pyright src benchmarks scripts regression_tests/test_box_requirements.py regression_tests/test_box_catalog.py regression_tests/test_c2b_followup.py || die "pyright"
python3 scripts/build_box_catalog.py --check || die "catalog drift"
cmp -s <(git show 22117bd:backend/regression_tests/test_stress_failures.py) regression_tests/test_stress_failures.py || die "protected test changed"
N=$(python3 -m pytest --collect-only -q -p no:cacheprovider regression_tests/test_box_requirements.py regression_tests/test_box_catalog.py regression_tests/test_c2b_followup.py | grep -c '::')
(
  set -euo pipefail
  pg=$(docker run --rm -d -p 127.0.0.1::5432 -e POSTGRES_USER=ops -e POSTGRES_PASSWORD=ops -e POSTGRES_DB=ops \
    -v "$ROOT/backend/sql/schema.sql:/docker-entrypoint-initdb.d/01-schema.sql:ro" postgres:16-alpine)
  trap 'docker stop "$pg" >/dev/null' EXIT
  rd=$(docker run --rm -d -p 127.0.0.1::6379 redis:7-alpine)
  trap 'docker stop "$pg" "$rd" >/dev/null' EXIT
  export DATABASE_URL="postgresql://ops:ops@$(docker port "$pg" 5432/tcp | head -1)/ops"
  export REDIS_URL="redis://$(docker port "$rd" 6379/tcp | head -1)/0"
  for i in {1..90}; do
    docker exec -e PGPASSWORD=ops "$pg" psql -h 127.0.0.1 -U ops -d ops -Atqc \
      "select to_regclass('public.robots') is not null" 2>/dev/null | grep -qx t &&
      docker exec "$rd" redis-cli ping | grep -qx PONG && break; sleep 1
  done
  docker inspect --format '{{.Id}} {{.Config.Image}}' "$pg" "$rd" > "$OUT/$SUITE-services.txt"
  python3 -m pytest -q -rs -p no:cacheprovider --junitxml="$OUT/$SUITE.xml" 2>&1 | tail -6 > "$OUT/$SUITE-tail.txt"
) || echo "suite returned non-zero (gate below decides)"
python3 - "$OUT/$SUITE.xml" "$N" <<'PY' || die "suite gate"
import sys
from xml.etree import ElementTree as ET
cases = ET.parse(sys.argv[1]).findall(".//testcase")
want = 355 + int(sys.argv[2])
skips = {c.get("name") for c in cases if c.find("skipped") is not None}
bad = [c.get("name") for c in cases if c.find("failure") is not None or c.find("error") is not None]
print(f"collected={len(cases)} (want {want}) failed/errors={len(bad)} skipped={sorted(skips)}")
assert len(cases) == want and not bad and skips == {
    "test_goal_status_matches_action_msgs_if_ros_available", "test_catalog_shelf_box_width_matches_pick"}
PY
echo "GATE PASS"
