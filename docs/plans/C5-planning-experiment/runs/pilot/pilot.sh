#!/usr/bin/env bash
set -uo pipefail
source /tmp/claude-1000/s/138496039595/scratchpad/env.sh
ROOT=/home/ubuntu/Documents/Grad/NU-CE27-Grad-Project
R=$ROOT/docs/plans/C5-planning-experiment/runs/pilot
OUT=$ROOT/backend/benchmarks/results/planning_parallelism
mkdir -p "$R" "$OUT"
cd "$ROOT/backend"
git rev-parse HEAD > "$R/head.txt"; git status --short >> "$R/head.txt"
for facts in on off; do
  echo "== facts $facts $(date -Is)" >> "$R/ollama-ps-log.txt"
  docker exec c5-ollama ollama ps >> "$R/ollama-ps-log.txt"
  if ! docker exec c5-ollama ollama ps | grep -q qwen2.5; then
    echo "rewarm $(date -Is)" >> "$R/ollama-ps-log.txt"
    curl -s --max-time 300 http://127.0.0.1:11434/v1/chat/completions -H 'Content-Type: application/json' \
      -d '{"model":"qwen2.5:7b-instruct","messages":[{"role":"user","content":"ready?"}],"max_tokens":4}' >> "$R/ollama-ps-log.txt"
    echo >> "$R/ollama-ps-log.txt"
  fi
  PYTHONPATH=src python3 -m benchmarks.run_benchmark --mode sim_mock \
    --configs M0_RULE_BASED,M1_LLM_OPEN_LOOP,M2_CYBERSCAPE_FULL \
    --scenarios PLAN_SIMPLE,PLAN_PARALLEL,PLAN_SWAP,PLAN_INFEASIBLE \
    --runs 1 --llm-timeout 120 --box-facts $facts \
    --output "$OUT/pilot-facts-$facts.json" 2>&1 | tee "$R/console-facts-$facts.txt"
  echo "exit ${PIPESTATUS[0]} $(date -Is)" >> "$R/console-facts-$facts.txt"
  docker exec c5-ollama ollama ps >> "$R/ollama-ps-log.txt"
done
