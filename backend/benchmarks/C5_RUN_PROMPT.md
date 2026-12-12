# C5 planning experiment: prompt for Claude on a new machine

Paste everything below the line into Claude Code, opened at the repository root, on branch `devvv2`.
It repeats the measurements made on the reference machine (GTX 1060 6 GB, power-capped to 35 W) on this
machine. The settings must stay the same so the numbers can be compared: only the hardware changes.

---

You are reproducing the C5 warehouse planning experiment on a new machine. Follow these steps in order. After
each step, check its output against the reference results below. If a step prints `STOP:`, stop and report it.

## Rules

- Use local inference only: Ollama in Docker on this machine's GPU, model `qwen2.5:7b-instruct`. Never use
  a cloud model. Never read or edit `backend/.env`. The script exports `OPENAI_BASE_URL`, `OPENAI_MODEL` and
  `OPENAI_API_KEY=ollama` itself.
- Postgres and Redis are throwaway containers on dynamic ports. Never use 5432 or 6379.
- Do not change the code, the prompt, the scenarios, the model, the context (8192) or the timeouts. If
  something fails, report it; do not fix it.
- Never run two pytest or benchmark processes at the same time. They share the services, and running them
  together causes `UndefinedTableError`.
- Do not commit or push. Do not run the five measured repetitions. Stop after step 9 and wait for review.
- Every step runs `bash backend/benchmarks/c5_reproduce.sh <step>`. Evidence goes to
  `docs/plans/C5-planning-experiment/runs/<host>-<date>/`, and benchmark JSON to
  `backend/benchmarks/results/planning_easy_<host>/`. The benchmark steps (`controls`, `pilot`, `diag`) can
  exceed the 10-minute Bash limit, so run them with `run_in_background: true`.

## Steps

0. **Prerequisites.**
   - Run `git log --oneline -6` on `devvv2`.
   - Check that `docker run --rm --gpus all ubuntu nvidia-smi` works. This needs the NVIDIA container
     toolkit.
   - Run `pip install -e "backend[dev]"` if `import langgraph, asyncpg` fails.
1. **`gpu`.** Record the GPU name, driver, VRAM, power limit and default power limit, and any throttle
   reasons. If the power limit is far below the default, or a slowdown is Active, say so before going on.
2. **`ollama`.** Start the `c5-ollama` container: `--gpus all`, volume `c4-ollama-models`,
   `OLLAMA_CONTEXT_LENGTH=8192`, port `127.0.0.1:11434`. Pull the model if it is missing. The log must show
   all 29/29 layers offloaded to the GPU.
3. **`warm`.** `ollama ps` must show `100% GPU` in PROCESSOR and `8192` in CONTEXT. If it shows CPU, stop.
4. **`speed`.** One fixed generation of 512 tokens at temperature 0, reported in tok/s. This number decides
   whether 120 s per call is enough: the longest reference answer is 1073 tokens, so you need about 10 tok/s
   or more.
5. **`services`.** Then **`tests`**: the three C5 test files must give `60 passed`.
6. **`controls`** (background). Three runs, each must end with `exit 0`:
   - the hand-authored control plans for EASY_SIMPLE, EASY_PARALLEL, EASY_PARALLEL_TRUCK_GATE and EASY_SEQUENTIAL;
   - the serialized control for EASY_PARALLEL;
   - M0 on EASY_SIMPLE.
7. **`pilot`** (background). M2 with box facts on and the `c5_easy` prompt, on the four EASY cases, at 120 s
   per model call. This is the main measurement.
8. **`diag`** (background). EASY_PARALLEL once, at 360 s per model call. Run this only if step 7 had a
   timeout.
9. **`down`.** Stops Postgres and Redis. Then report and stop.

Optional: run `suite` (the whole backend suite, alone) after `services`. Reference: `480 passed, 2 skipped`.

## The report

Write a table with one row per case: EASY_SIMPLE, EASY_PARALLEL, EASY_PARALLEL_TRUCK_GATE and EASY_SEQUENTIAL, plus the
controls. Keep three questions in separate columns:

1. **Harness:** did the run finish with `exit 0`?
2. **Model:** was the plan correct? Report `plan_first.ok` and `plan_accepted.ok`, the first failed check,
   and the number of attempts.
3. **Dispatcher:** did it execute correctly? Report `runtime.ok`, the robot assignment, for EASY_SEQUENTIAL
   the inspection `completed_at` and the pickup `claimed_at`, and the three-way overlap (or "not measured").

Also report, per model call:

- latency;
- input and output tokens;
- timeouts, and output tokens per second (from `<output>.calls/` or the Ollama log);
- the GPU state before and after (`gpu-before-pilot.txt`, `gpu-after-pilot.txt`).

Each result JSON has a `planning` block per row and a `planning_summary` table. Read those; do not grade
the plans yourself.

## Reference results (GTX 1060 6 GB at a 35 W power cap, Ollama 0.40.21, model id 845dbda0ea48)

| Run | Result |
|---|---|
| C5 tests | 60 passed |
| Full suite | 480 passed, 2 skipped |
| Speed | about 4.2–5.0 tok/s (at the cap); about 16 tok/s in the first, unthrottled pilot |
| Controls, 4 EASY cases | all COMPLETED. Sequential control: pickup claimed 0.064 s after the inspection completed, on a different robot |
| Serialized control, EASY_PARALLEL | COMPLETED, three-way overlap 0 (expected) |
| M0, EASY_SIMPLE | COMPLETED |
| M2 pilot, EASY_SIMPLE | correct plan, accepted, executed; 117 s |
| M2 pilot, EASY_PARALLEL / EASY_SWAP / EASY_SEQUENTIAL | 8 of 10 calls timed out at 120 s. The one complete SEQUENTIAL answer gated the right step but left out the scout's NAVIGATE_TO, so the validator rejected it |
| Diag, EASY_PARALLEL at 360 s | 270.7 s, 3876 in / 1073 out tokens; first plan passed all 12 checks; accepted on attempt 1; COMPLETED on husky1 / husky2 / jackal1; inspection done (0.533 s) before the gated trip was claimed (0.559 s); three-way overlap 0.125 s; makespan 1.02 s |

The reference evidence is in `docs/plans/C5-planning-experiment/runs/easy-pilot/`. Its `README.md` and
`digest.md` hold the per-case detail, and `diag-parallel-360/` holds the 360 s diagnostic. The reference JSON
is in `backend/benchmarks/results/planning_easy/`.

Known limitations:

- In sim_mock a task lasts 0.1–0.7 s. A three-way overlap of 0 to 0.03 s on the parallel control is a timing
  artefact, not a fault.
- The model's correct answers follow the naming and shape of the prompt's worked examples.

---

# The live-fleet (robot) tests on the new machine

These are separate from C5. They need the Gazebo fleet image, and their scripts live in `docs/plans/`. The
scripts use the absolute path `/home/ubuntu/Documents/Grad/NU-CE27-Grad-Project`. Either clone to that path,
or run the following first and commit nothing:

```
grep -rl /home/ubuntu/Documents/Grad/NU-CE27-Grad-Project docs/plans/C1b-live-navigation/qs docs/plans/C2b-box-grounding/qs \
  | xargs sed -i "s#/home/ubuntu/Documents/Grad/NU-CE27-Grad-Project#$PWD#g"
```

- **C1b, one API navigation mission on the live fleet.** Follow `docs/plans/C1b-live-navigation/quickstart.md`
  step by step (steps 0–9). Run steps 4, 5, 6 and 9 in the background. A `STOP:` means: run step 8
  (teardown) and report. Do not run the C1 drive itself (`smoke_mixed_fleet.py` without `--checks-only`).
- **C2b, box grounding gates (no fleet).** Run `bash docs/plans/C2b-box-grounding/qs/gate.sh`. It must print
  `GATE PASS`.
