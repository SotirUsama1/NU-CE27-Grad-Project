#!/usr/bin/env bash
# C5 planning experiment: reproduce the measurements of 2026-12 on another machine, one step per call.
#
#   bash backend/benchmarks/c5_reproduce.sh <step>
#
# Steps, in order: gpu, ollama, warm, speed, services, tests, controls, pilot, diag, suite, down.
# Each step writes its evidence to $C5_EVIDENCE (default docs/plans/C5-planning-experiment/runs/<host>-<date>)
# and its benchmark JSON to backend/benchmarks/results/$C5_RESULTS (default planning_easy_<host>).
# A failed check prints "STOP: ..." and exits non-zero: do not run the next step.
#
# Same settings as the reference runs: Ollama ollama/ollama in Docker with the GPU, model qwen2.5:7b-instruct
# (Q4_K_M, id 845dbda0ea48 on the reference machine), OLLAMA_CONTEXT_LENGTH=8192, 127.0.0.1:11434, sim_mock,
# --box-facts on, --planner-prompt c5_easy, --runs 1, --llm-timeout 120 (diag: 360). backend/.env is never read
# for the model: every step exports the OPENAI_* variables itself. Postgres/Redis are throwaway containers on
# dynamic ports, never 5432/6379.
set -uo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
B=$ROOT/backend
HOST=$(hostname -s)
EV=${C5_EVIDENCE:-$ROOT/docs/plans/C5-planning-experiment/runs/$HOST-$(date +%Y%m%d)}
OUT=$B/benchmarks/results/${C5_RESULTS:-planning_easy_$HOST}
MODEL=qwen2.5:7b-instruct
OLLAMA=c5-ollama
TIMEOUT=${C5_TIMEOUT:-120}
mkdir -p "$EV" "$OUT"

die() { echo "STOP: $*" >&2; exit 1; }
llm_env() { export OPENAI_BASE_URL=http://127.0.0.1:11434/v1 OPENAI_MODEL=$MODEL OPENAI_API_KEY=ollama; }
svc_env() {
  [ -f "$EV/services.env" ] || die "no services: run the services step first"
  # shellcheck disable=SC1091
  . "$EV/services.env"
  export DATABASE_URL REDIS_URL
}
head_info() { { date -Is; git -C "$ROOT" rev-parse HEAD; git -C "$ROOT" status --short; } > "$EV/head-$1.txt"; }

warm() {  # $1 = label
  local t0 t1
  t0=$(date +%s)
  curl -sf --max-time 300 http://127.0.0.1:11434/v1/chat/completions -H 'Content-Type: application/json' \
    -d "{\"model\":\"$MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"Reply with the single word: ready\"}],\"max_tokens\":8}" \
    > "$EV/warmup-$1.json" || die "warm-up request failed"
  t1=$(date +%s)
  { echo "== $1 $(date -Is) warm-up $((t1 - t0)) s"; docker exec $OLLAMA ollama ps; } | tee -a "$EV/ollama-ps-log.txt"
  docker exec $OLLAMA ollama ps | grep -q "$MODEL" || die "model not loaded after warm-up"
  if docker exec $OLLAMA ollama ps | grep "$MODEL" | grep -q "100% CPU"; then die "model runs on CPU only"; fi
}

bench() {  # name, extra args...
  local name=$1; shift
  ( cd "$B" && PYTHONPATH=src python3 -m benchmarks.run_benchmark --mode sim_mock --runs 1 \
      --llm-timeout "$TIMEOUT" --box-facts on --planner-prompt c5_easy --output "$OUT/$name.json" "$@" ) \
    2>&1 | tee "$EV/console-$name.txt"
  local rc=${PIPESTATUS[0]}
  echo "exit $rc $(date -Is)" >> "$EV/console-$name.txt"
  return "$rc"
}

case "${1:-}" in
gpu)  # which GPU, its power limit and whether it is throttled right now
  nvidia-smi > "$EV/nvidia-smi.txt" || die "nvidia-smi failed"
  nvidia-smi -q -d PERFORMANCE,POWER,CLOCK > "$EV/gpu-perf.txt"
  nvidia-smi --query-gpu=name,driver_version,memory.total,power.limit,power.default_limit,pstate,temperature.gpu \
    --format=csv | tee "$EV/gpu-summary.csv"
  grep -E "SW Power Cap|HW Slowdown|SW Thermal Slowdown|HW Thermal Slowdown" "$EV/gpu-perf.txt"
  echo "If a slowdown above says Active under load, or power.limit is far below power.default_limit, say so in the report."
  ;;
ollama)  # start (or reuse) the Ollama container with the GPU and pull the model
  if docker ps -a --format '{{.Names}}' | grep -qx $OLLAMA; then
    docker start $OLLAMA > /dev/null || die "cannot start $OLLAMA"
  else
    docker run -d --name $OLLAMA --gpus all -v c4-ollama-models:/root/.ollama -e OLLAMA_CONTEXT_LENGTH=8192 \
      -p 127.0.0.1:11434:11434 ollama/ollama:latest > /dev/null || die "docker run ollama (nvidia container toolkit?)"
  fi
  for _ in $(seq 60); do curl -sf http://127.0.0.1:11434/api/version > /dev/null && break; sleep 1; done
  curl -sf http://127.0.0.1:11434/api/version > /dev/null || die "ollama not answering on 127.0.0.1:11434"
  docker exec $OLLAMA ollama list | grep -q "$MODEL" || docker exec $OLLAMA ollama pull $MODEL || die "pull $MODEL"
  { docker exec $OLLAMA ollama --version; docker exec $OLLAMA ollama list;
    docker inspect $OLLAMA --format '{{.Image}} {{json .Config.Env}} {{json .HostConfig.DeviceRequests}}'; } \
    | tee "$EV/ollama-container.txt"
  docker logs $OLLAMA 2>&1 | grep -iE "inference compute|library=|offload" | tail -5 | tee -a "$EV/ollama-container.txt"
  ;;
warm)  # load the model; must show GPU in PROCESSOR and 8192 in CONTEXT
  warm manual
  ;;
speed)  # one fixed generation: prompt and generation tokens per second (the number that decides timeouts)
  warm speed
  curl -sf --max-time 600 http://127.0.0.1:11434/api/generate -d "{\"model\":\"$MODEL\",\"stream\":false,
    \"options\":{\"temperature\":0,\"num_predict\":512,\"seed\":1},
    \"prompt\":\"List twenty warehouse safety rules, one per line, numbered.\"}" > "$EV/speed.json" \
    || die "speed request failed"
  python3 - "$EV/speed.json" <<'PY' | tee "$EV/speed.txt"
import json, sys
r = json.load(open(sys.argv[1]))
pe, pd = r.get("prompt_eval_count", 0), r.get("prompt_eval_duration", 1) / 1e9
ec, ed = r["eval_count"], r["eval_duration"] / 1e9
print(f"prompt {pe} tok in {pd:.2f} s; generation {ec} tok in {ed:.2f} s = {ec / ed:.1f} tok/s")
print("reference machine: GTX 1060 6 GB, ~16 tok/s unthrottled (first pilot), ~4.2 tok/s at a 35 W cap")
print(f"EASY_PARALLEL answer (1073 tokens) would take ~{1073 / (ec / ed):.0f} s of generation, plus prompt reading")
PY
  nvidia-smi -q -d PERFORMANCE,POWER > "$EV/gpu-after-speed.txt"
  ;;
services)  # throwaway Postgres (with schema) and Redis on dynamic ports
  [ -f "$EV/services.env" ] && die "services already recorded in $EV/services.env: run down first"
  pg=$(docker run --rm -d -p 127.0.0.1::5432 -e POSTGRES_USER=ops -e POSTGRES_PASSWORD=ops -e POSTGRES_DB=ops \
    -v "$B/sql/schema.sql:/docker-entrypoint-initdb.d/01-schema.sql:ro" postgres:16-alpine) || die "postgres"
  rd=$(docker run --rm -d -p 127.0.0.1::6379 redis:7-alpine) || { docker stop "$pg"; die "redis"; }
  cat > "$EV/services.env" <<EOF
PG_ID=$pg
RD_ID=$rd
DATABASE_URL=postgresql://ops:ops@$(docker port "$pg" 5432/tcp | head -1)/ops
REDIS_URL=redis://$(docker port "$rd" 6379/tcp | head -1)/0
EOF
  for _ in $(seq 90); do
    docker exec -e PGPASSWORD=ops "$pg" psql -h 127.0.0.1 -U ops -d ops -Atqc \
      "select to_regclass('public.robots') is not null" 2>/dev/null | grep -qx t &&
      docker exec "$rd" redis-cli ping 2>/dev/null | grep -qx PONG && { cat "$EV/services.env"; exit 0; }
    sleep 1
  done
  die "services not ready in 90 s"
  ;;
tests)  # the C5 tests (no model; reference: 60 passed)
  svc_env
  ( cd "$B" && OPENAI_API_KEY='' python3 -m pytest -q -p no:cacheprovider regression_tests/test_planning_easy.py \
      regression_tests/test_planning_experiment.py regression_tests/test_benchmarks.py ) 2>&1 | tee "$EV/tests.txt"
  exit "${PIPESTATUS[0]}"
  ;;
suite)  # the whole backend suite (reference: 480 passed, 2 skipped); run alone, never next to another pytest
  svc_env
  ( cd "$B" && OPENAI_API_KEY='' python3 -m pytest -q -rs -p no:cacheprovider ) 2>&1 | tee "$EV/suite.txt"
  exit "${PIPESTATUS[0]}"
  ;;
controls)  # hand-authored plans through the real validator and sim_mock, and M0; no model involved
  svc_env; llm_env; head_info controls
  bench controls --configs CONTROL_PARALLEL --scenarios EASY_SIMPLE,EASY_PARALLEL,EASY_PARALLEL_TRUCK_GATE,EASY_SEQUENTIAL
  bench control-serialized --configs CONTROL_SEQUENTIAL --scenarios EASY_PARALLEL
  bench m0 --configs M0_RULE_BASED --scenarios EASY_SIMPLE
  ;;
pilot)  # the easy-box pilot: M2 + facts + c5_easy on the four EASY cases, 120 s per model call
  svc_env; llm_env; head_info pilot
  nvidia-smi -q -d PERFORMANCE,POWER > "$EV/gpu-before-pilot.txt"
  warm before-m2
  bench m2 --configs M2_CYBERSCAPE_FULL --scenarios EASY_SIMPLE,EASY_PARALLEL,EASY_PARALLEL_TRUCK_GATE,EASY_SEQUENTIAL
  nvidia-smi -q -d PERFORMANCE,POWER > "$EV/gpu-after-pilot.txt"
  docker exec $OLLAMA ollama ps >> "$EV/ollama-ps-log.txt"
  docker logs $OLLAMA 2>&1 | grep -E "GIN|n_tokens" | tail -40 > "$EV/ollama-log-pilot.txt"
  ;;
diag)  # the 360 s diagnostic: EASY_PARALLEL once
  svc_env; llm_env; head_info diag; TIMEOUT=${C5_TIMEOUT:-360}
  nvidia-smi -q -d PERFORMANCE,POWER > "$EV/gpu-before-diag.txt"
  warm before-diag
  bench diag-parallel-360 --configs M2_CYBERSCAPE_FULL --scenarios EASY_PARALLEL
  nvidia-smi -q -d PERFORMANCE,POWER > "$EV/gpu-after-diag.txt"
  docker logs $OLLAMA 2>&1 | grep -E "GIN|n_tokens" | tail -12 > "$EV/ollama-log-diag.txt"
  ;;
down)  # stop the throwaway services this script started (Ollama keeps running)
  svc_env
  docker stop "$PG_ID" "$RD_ID" > /dev/null
  mv "$EV/services.env" "$EV/services.env.stopped"
  echo "services stopped"
  ;;
*)
  sed -n 2,16p "$0"; exit 2
  ;;
esac
