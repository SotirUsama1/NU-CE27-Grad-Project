#!/usr/bin/env bash
# The team's hard missions (docs/plans/hard-40.md) in sim_mock, one run each; verdicts in <OUT>/summary.md.
#
#   bash tests/run_hard40.sh                         the rules (M0+), free
#   ARMS="M0_PLUS QWEN" bash tests/run_hard40.sh     also Qwen (container c5-ollama must be running)
#   ARMS=SONNET bash tests/run_hard40.sh             Claude Sonnet 4.6 on Bedrock (keys in backend/.env), paid
#   FLEET_MIR2=1 bash tests/run_hard40.sh           with the fourth robot, mir2
#   CASES=H01,H17 bash tests/run_hard40.sh           only these
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
. "$ROOT/tests/lib/services.sh"
OUT=${OUT:-$ROOT/tests/runs/hard40-$(date +%Y%m%d-%H%M%S)}
ARMS=${ARMS:-M0_PLUS}
FLEET_FILE=data/fleet_specs.json; [ "${FLEET_MIR2:-0}" = 1 ] && FLEET_FILE=data/fleet_specs_mir2.json
CASES=${CASES:-$(for n in $(seq -w 1 40); do printf 'H%s,' "$n"; done | sed 's/,$//')}
mkdir -p "$OUT"
start_services || exit 1

arm() {  # label, config, environment...; every case is its own process, so one that crashes stops no other
    local label=$1 config=$2 case; shift 2
    mkdir -p "$OUT/$label"
    for case in ${CASES//,/ }; do
        in_backend env FLEET_SPECS_PATH="$FLEET_FILE" FIXED_BOXES_UNPICKABLE=1 "$@" python3 -m benchmarks.run_benchmark --mode sim_mock --runs 1 \
            --configs "$config" --planner-prompt compact --llm-timeout 240 --execution-timeout 60 \
            --scenarios "$case" --output "$OUT/$label/$case.json" > "$OUT/$label/$case.log" 2>&1 \
            || echo "  $case exit $? (see $OUT/$label/$case.log)"
        echo "[hard40] $(date +%T) $label $(grep "^1 $config $case" "$OUT/$label/$case.log" || echo "$case: no result")"
    done
}
for label in $ARMS; do
    case $label in
        M0_PLUS) arm M0_PLUS M0_PLUS ;;
        QWEN) arm QWEN M2_CYBERSCAPE_FULL OPENAI_BASE_URL=http://127.0.0.1:11434/v1 OPENAI_API_KEY=ollama \
            OPENAI_MODEL=qwen2.5:7b-instruct OPENAI_JSON_MODE=1 ;;
        SONNET) arm SONNET M2_CYBERSCAPE_FULL LLM_PROVIDER=bedrock \
            BEDROCK_MODEL="${BEDROCK_MODEL:-global.anthropic.claude-sonnet-4-6}" ;;
        *) echo "unknown arm $label" ;;
    esac
done
stop_services
in_backend python3 -m benchmarks.hard40_report $(for l in $ARMS; do printf '%s=%s ' "$l" "$OUT/$l"; done) \
    > "$OUT/summary.md" 2>&1
cat "$OUT/summary.md"
