#!/usr/bin/env bash
# C6 F3 (T015): M0, M0+ (C6 rules), the LLM in the old format (c5_easy prompt, box facts on) and in the compact format on
# the ladder dev texts (S1-S4, S6, S9) and the four EASY cases (S5 and SC-002), sim_mock, one run each. Model:
# Ollama qwen2.5:7b-instruct at 127.0.0.1:11434 (container c5-ollama). Results and summary in tests/runs/f3-<time>/.
#
#   bash tests/run_f3.sh                 all three arms
#   ARMS="LLM_COMPACT" bash tests/run_f3.sh
#   JSON_MODE=0 bash tests/run_f3.sh   without JSON mode
#   HELDOUT=1 bash tests/run_f3.sh     dev texts and Claude's held-out set (T020)
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
. "$ROOT/tests/lib/services.sh"
OUT=${OUT:-$ROOT/tests/runs/f3-$(date +%Y%m%d-%H%M%S)}
ARMS=${ARMS:-M0 M0_PLUS LLM_COMPACT LLM_OLD}
TIMEOUT=${TIMEOUT:-240}
JSON_MODE=${JSON_MODE:-1}  # 1 (default since runs/f3-json): the model server may only write valid JSON
CASES=$(for k in S1 S2 S3 S4 S6 S7 S8 S9; do for n in 1 2 3; do printf '%s_%s,' $k $n; done; done)
CASES="${CASES}EASY_SIMPLE,EASY_PARALLEL,EASY_PARALLEL_TRUCK_GATE,EASY_SEQUENTIAL"
# HELDOUT=1 adds Claude's held-out set (T017, 20 cases HC_<kind>_<n>), reported apart in the summary
if [ "${HELDOUT:-0}" = 1 ]; then
    for k in S1:3 S2:3 S3:2 S4:2 S5:2 S6:2 S7:2 S8:2 S9:2; do
        for n in $(seq 1 "${k#*:}"); do CASES="$CASES,HC_${k%:*}_$n"; done
    done
fi
mkdir -p "$OUT"
docker exec c5-ollama ollama ps > "$OUT/ollama-ps-before.txt" 2>&1
start_services || exit 1

arm() {  # label, run_benchmark args...
    local label=$1; shift
    echo "[f3] $label $(date +%T)"
    in_backend env OPENAI_BASE_URL=http://127.0.0.1:11434/v1 OPENAI_MODEL=qwen2.5:7b-instruct OPENAI_API_KEY=ollama \
        OPENAI_JSON_MODE=$JSON_MODE \
        python3 -m benchmarks.run_benchmark --mode sim_mock --runs 1 --llm-timeout "$TIMEOUT" \
        --scenarios "$CASES" --output "$OUT/$label.json" "$@" > "$OUT/$label.log" 2>&1 \
        || echo "  exit $? (see $OUT/$label.log)"
}
for label in $ARMS; do
    case $label in
        M0) arm M0 --configs M0_RULE_BASED ;;
        M0_PLUS) arm M0_PLUS --configs M0_PLUS --planner-prompt compact ;;
        LLM_OLD) arm LLM_OLD --configs M2_CYBERSCAPE_FULL --box-facts on --planner-prompt c5_easy ;;
        LLM_COMPACT) arm LLM_COMPACT --configs M2_CYBERSCAPE_FULL --planner-prompt compact ;;
    esac
done
stop_services
docker exec c5-ollama ollama ps > "$OUT/ollama-ps-after.txt" 2>&1
in_backend sh -c "PYTHONPATH=src:. python3 scripts/f3_summary.py $(for l in $ARMS; do printf '%s=%s ' "$l" "$OUT/$l.json"; done)" \
    > "$OUT/summary.md" 2>&1
cat "$OUT/summary.md"
