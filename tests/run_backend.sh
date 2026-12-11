#!/usr/bin/env bash
# Backend test suite, no simulator: every pytest test under backend/ against a throwaway Postgres (with the schema)
# and Redis. Runs as your user, so no root-owned files are left behind. Exit code = pytest's.
#
#   bash tests/run_backend.sh                 the whole suite
#   bash tests/run_backend.sh -k planning     extra arguments go to pytest
#   REBUILD=1 bash tests/run_backend.sh       rebuild the test image (after backend/pyproject.toml changes)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE=cyberscape/backend-tests
# shellcheck source=tests/lib/services.sh
. "$ROOT/tests/lib/services.sh"

if [ "${REBUILD:-0}" = 1 ] || ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    echo "[suite] building $IMAGE"
    docker build -q -f "$ROOT/tests/Dockerfile.backend" -t "$IMAGE" "$ROOT/backend" >/dev/null
fi

start_services
echo "[suite] backend tests on $(git -C "$ROOT" rev-parse --abbrev-ref HEAD) $(git -C "$ROOT" rev-parse --short HEAD)"
in_backend python3 -m pytest -q -rfEs -p no:cacheprovider "$@"
