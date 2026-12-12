#!/usr/bin/env bash
# C6 refactor gate (docs/plans/C6-planning-v2/constitution.md §3). No model, no simulator.
#
#   bash tests/run_baseline.sh record    save the baseline to docs/plans/C6-planning-v2/runs/baseline/
#   bash tests/run_baseline.sh compare   rerun and diff against it; exit 0 only when nothing changed
#
# It runs the whole pytest suite, M0 on the twelve historical cases, and CONTROL_PARALLEL / CONTROL_SEQUENTIAL
# on the four EASY cases in sim_mock, then keeps a digest of each (backend/scripts/baseline_digest.py).
# Raw output goes to tests/runs/<time>-baseline/.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE=${1:-}
BASE=$ROOT/docs/plans/C6-planning-v2/runs/baseline
OUT=$ROOT/tests/runs/$(date +%Y%m%d-%H%M%S)-baseline
EASY=EASY_SIMPLE,EASY_PARALLEL,EASY_PARALLEL_TRUCK_GATE,EASY_SEQUENTIAL
case "$MODE" in record | compare) ;; *) echo "usage: $0 record|compare" >&2; exit 2 ;; esac
[ "$MODE" = compare ] && [ ! -f "$BASE/pytest.txt" ] && { echo "no baseline: run record first" >&2; exit 2; }
# shellcheck source=tests/lib/services.sh
. "$ROOT/tests/lib/services.sh"
mkdir -p "$OUT"
start_services || exit 1

echo "[baseline] pytest"
in_backend python3 -m pytest -q -p no:cacheprovider --junitxml="$OUT/pytest.xml" > "$OUT/pytest.log" 2>&1
tail -1 "$OUT/pytest.log"

bench() {  # name, args...
    local name=$1; shift
    echo "[baseline] $name"
    in_backend python3 -m benchmarks.run_benchmark --mode sim_mock --output "$OUT/$name.json" "$@" \
        > "$OUT/$name.log" 2>&1 || echo "  exit $? (see $OUT/$name.log)"
}
bench m0 --configs M0_RULE_BASED
bench control-parallel --configs CONTROL_PARALLEL --box-facts on --planner-prompt c5_easy --scenarios $EASY
bench control-sequential --configs CONTROL_SEQUENTIAL --box-facts on --planner-prompt c5_easy --scenarios $EASY

digest() { in_backend python3 scripts/baseline_digest.py "$@"; }
digest pytest "$OUT/pytest.xml" > "$OUT/pytest.txt"
digest bench "$OUT/m0.json" "$OUT/control-parallel.json" "$OUT/control-sequential.json" > "$OUT/bench.txt"
echo "[baseline] $(grep -c '^passed' "$OUT/pytest.txt") passed, $(grep -vc '^passed' "$OUT/pytest.txt") not," \
    "$(wc -l < "$OUT/bench.txt") benchmark cases"

# Lint findings as "file: rule" (line numbers move in a refactor), and the pyright total.
DIRS="src benchmarks regression_tests scripts"
in_backend sh -c "ruff check --output-format concise $DIRS; ruff format --check --output-format concise $DIRS" \
    2>&1 | grep -E '^[^ ]+\.py:[0-9]+:[0-9]+: ' | sed -E 's/:[0-9]+:[0-9]+: ([A-Za-z0-9]+).*/: \1/' \
    | sort -u > "$OUT/lint.txt"
in_backend sh -c "PYTHONPATH=src:. pyright src benchmarks" 2>&1 | tail -1 > "$OUT/pyright.txt"
echo "[baseline] $(wc -l < "$OUT/lint.txt") lint findings; pyright: $(cat "$OUT/pyright.txt")"

if [ "$MODE" = record ]; then
    mkdir -p "$BASE"
    cp "$OUT/pytest.txt" "$OUT/bench.txt" "$OUT/lint.txt" "$OUT/pyright.txt" "$BASE/"
    { git -C "$ROOT" rev-parse HEAD; git -C "$ROOT" status --short; } > "$BASE/head.txt"
    echo "[baseline] recorded in $BASE"
    exit 0
fi
status=0
for f in pytest bench pyright; do
    if diff -u "$BASE/$f.txt" "$OUT/$f.txt" > "$OUT/$f.diff"; then
        echo "[baseline] $f: same"
    else
        echo "[baseline] $f: CHANGED (see $OUT/$f.diff)"; status=1
    fi
done
comm -13 "$BASE/lint.txt" "$OUT/lint.txt" > "$OUT/lint.new"   # lint may only shrink
if [ -s "$OUT/lint.new" ]; then
    echo "[baseline] lint: NEW findings (see $OUT/lint.new)"; status=1
else
    echo "[baseline] lint: no new findings ($(comm -23 "$BASE/lint.txt" "$OUT/lint.txt" | wc -l) fixed)"
fi
exit $status
