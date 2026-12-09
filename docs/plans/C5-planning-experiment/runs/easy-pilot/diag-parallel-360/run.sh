#!/usr/bin/env bash
# Diagnostic: EASY_PARALLEL once, M2 + c5_easy + facts on, 360 s per model call, power settings unchanged.
set -uo pipefail
source /tmp/claude-1000/s/138496039595/scratchpad/env.sh
ROOT=/home/ubuntu/Documents/Grad/NU-CE27-Grad-Project
D=$ROOT/docs/plans/C5-planning-experiment/runs/easy-pilot/diag-parallel-360
cd "$ROOT/backend"
{ git rev-parse HEAD; git status --short; } > "$D/head.txt"
nvidia-smi -q -d PERFORMANCE,POWER > "$D/gpu-before.txt"
date -Is > "$D/warmup.txt"
curl -s --max-time 300 http://127.0.0.1:11434/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"qwen2.5:7b-instruct","messages":[{"role":"user","content":"Reply with the single word: ready"}],"max_tokens":8}' >> "$D/warmup.txt"
docker exec c5-ollama ollama ps > "$D/ollama-ps.txt"
PYTHONPATH=src OPENAI_BASE_URL=http://127.0.0.1:11434/v1 OPENAI_MODEL=qwen2.5:7b-instruct OPENAI_API_KEY=ollama \
  python3 -m benchmarks.run_benchmark --mode sim_mock --runs 1 --llm-timeout 360 --box-facts on \
  --planner-prompt c5_easy --configs M2_CYBERSCAPE_FULL --scenarios EASY_PARALLEL \
  --output benchmarks/results/planning_easy/diag-parallel-360.json 2>&1 | tee "$D/console.txt"
echo "exit ${PIPESTATUS[0]} $(date -Is)" >> "$D/console.txt"
nvidia-smi -q -d PERFORMANCE,POWER > "$D/gpu-after.txt"
docker exec c5-ollama ollama ps >> "$D/ollama-ps.txt"
docker logs c5-ollama 2>&1 | grep -E "GIN|n_tokens" | tail -12 > "$D/ollama-log-tail.txt"
