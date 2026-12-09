#!/usr/bin/env bash
# C5 iteration 2 easy-box pilot: reproduction. Needs: disposable PostgreSQL + Redis (DATABASE_URL, REDIS_URL),
# local Ollama container c5-ollama (GPU, c4-ollama-models, 127.0.0.1:11434, OLLAMA_CONTEXT_LENGTH=8192).
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/../../../../.." && pwd)
R=$ROOT/docs/plans/C5-planning-experiment/runs/easy-pilot
OUT=$ROOT/backend/benchmarks/results/planning_easy
mkdir -p "$R" "$OUT"
export OPENAI_BASE_URL=http://127.0.0.1:11434/v1 OPENAI_MODEL=qwen2.5:7b-instruct OPENAI_API_KEY=ollama
cd "$ROOT/backend"
{ git rev-parse HEAD; git status --short; } > "$R/head.txt"
warm() {
  echo "== $1 $(date -Is)" >> "$R/ollama-ps-log.txt"
  curl -s --max-time 300 http://127.0.0.1:11434/v1/chat/completions -H 'Content-Type: application/json' \
    -d '{"model":"qwen2.5:7b-instruct","messages":[{"role":"user","content":"Reply with the single word: ready"}],"max_tokens":8}' \
    > "$R/warmup-$1.json"
  docker exec c5-ollama ollama ps >> "$R/ollama-ps-log.txt"
}
bench() {  # name, extra args...
  local name=$1; shift
  PYTHONPATH=src python3 -m benchmarks.run_benchmark --mode sim_mock --runs 1 --llm-timeout 120 \
    --box-facts on --planner-prompt c5_easy --output "$OUT/$name.json" "$@" 2>&1 | tee "$R/console-$name.txt"
  echo "exit ${PIPESTATUS[0]} $(date -Is)" >> "$R/console-$name.txt"
}
bench controls --configs CONTROL_PARALLEL --scenarios EASY_SIMPLE,EASY_PARALLEL,EASY_SWAP,EASY_SEQUENTIAL
bench control-serialized --configs CONTROL_SEQUENTIAL --scenarios EASY_PARALLEL
bench m0 --configs M0_RULE_BASED --scenarios EASY_SIMPLE
warm before-m2
bench m2 --configs M2_CYBERSCAPE_FULL --scenarios EASY_SIMPLE,EASY_PARALLEL,EASY_SWAP,EASY_SEQUENTIAL
docker exec c5-ollama ollama ps >> "$R/ollama-ps-log.txt"
