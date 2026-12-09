# C5 iteration 2 — easy-box pilot: reviewer packet (2026-12-09)

Scope: planning and backend dispatch for selected easy boxes in **sim_mock**. Not shown: the full inventory,
physical pick/place, Gazebo. One run per case. Changes are local and uncommitted on devvv2, with no push and no
repetitions.

## Boxes (Sim `shelf_easy_boxes.yaml` ∩ backend catalog, fleet profiles, topo)

| Box | YAML list | Rack | Level | kg | depth×width m | Eligible (backend) | Role |
|---|---|---|---|---|---|---|---|
| A-037 | huskies_level_2 | rack_a2_1 | 2 | 2.0 | 0.4×0.5 | husky1, husky2 | cargo, all EASY cases |
| D-006 | huskies_level_2 | rack_d1_0 | 2 | 2.0 | 0.4×0.5 | husky1, husky2 | cargo, PARALLEL/SWAP |
| A-009 | jackal_level_1 | rack_a1_0 | 1 | 2.0 | 0.4×0.5 | none for transport | jackal1 inspection place; not picked |
| A-004, D-038 | huskies_level_2 | rack_a1_0, rack_d2_1 | 2 | 2.0 | 0.4×0.5 | husky1, husky2 | c5_easy worked examples only |

The YAML's 0.85 m-wide B and D boxes (B-002, D-001, …) exceed the backend's max_shelf_box_m.width of 0.6, so no
robot is eligible and they are not used. The drift test is `test_easy_boxes_agree_with_the_sim_list_catalog_fleet_and_map`.

## What changed (changes.diff)

- `scenarios.py`: EASY_SIMPLE, EASY_PARALLEL, EASY_SWAP and EASY_SEQUENTIAL are opt-in and selected by ID only;
  the texts are verbatim from the brief.
- `prompts.py`: the `c5_easy` variant (benchmark only; the default variant is byte-identical to HEAD, see
  `default-prompt-identity.txt`). It replaces the B-003/C-003 examples with A-004/D-038, adds units and shelf
  levels, one affinity group per box, and the two kinds of waiting. On a retry it shows the previous candidate
  compactly with deduplicated errors.
  Threaded through `interpretation.make_interpretation_node(planner_prompt)`, `graph.build_graph`,
  `runtime.run_case` and `run_benchmark --planner-prompt`. No scenario-ID logic exists in the system path.
- `planning.py`:
  - EASY_FIXTURE_FACTS and EASY expectations.
  - `separate_cargo_groups`.
  - `start_after`: every step of the waiting robot's group, its first NAVIGATE_TO included, must come
    transitively after the inspection, and the inspection must run on its own INSPECT group.
  - `_sequence_evidence`: task IDs, robots, inspection completed_at, first cargo claimed_at, the stored
    dependency path, and different robots.
  - `eligible_robot`.
  - Parallelism reports "not measured" when nothing ran.
- `trace.task_rows` now records `task_id`.
- Tests: `regression_tests/test_planning_easy.py` (26) and the updated `test_planning_experiment.py`.

## Tests and gates

- Full suite run alone (`suite.txt`): **480 passed, 2 skipped**. The skips are the known ones: `SHELF_MAX_WIDTH`
  waits on origin/devvv, and ROS `action_msgs` is missing. An earlier run overlapped with a second pytest
  process on the same disposable stores and showed 2 `UndefinedTableError` errors; they did not recur alone.
- ruff and pyright are clean on the touched files. The one ISC004 at `run_benchmark.py:247` was there before
  these changes.
- Mutations fail their named check:
  - missing sequence dependency → `first_navigation_waits`;
  - gating only the load or only the loaded trip → `first_navigation_waits`;
  - an early staging move → `first_navigation_waits`;
  - inspection inside the cargo group → `inspection_on_scout_group`;
  - swap still gating the dock → `one_inspection_at_node` or `inspection_before_loaded_trip`;
  - serialized shipments → `branches_independent`;
  - merged shipments → `separate_cargo_groups`;
  - correct-looking timestamps without the stored dependency → `stored_dependency_path`;
  - early claim → `first_pickup_after_inspection_completed`;
  - one robot doing both → `different_robots`.

## Reproduction

`runs/easy-pilot/easy_pilot.sh` needs disposable PostgreSQL and Redis (DATABASE_URL, REDIS_URL) and the
`c5-ollama` container (`ollama/ollama:latest`, `--gpus all`, volume c4-ollama-models, 127.0.0.1:11434,
OLLAMA_CONTEXT_LENGTH=8192). The core command:

    cd backend && OPENAI_BASE_URL=http://127.0.0.1:11434/v1 OPENAI_MODEL=qwen2.5:7b-instruct OPENAI_API_KEY=ollama \
      PYTHONPATH=src python3 -m benchmarks.run_benchmark --mode sim_mock --runs 1 --llm-timeout 120 \
      --box-facts on --planner-prompt c5_easy --configs M2_CYBERSCAPE_FULL \
      --scenarios EASY_SIMPLE,EASY_PARALLEL,EASY_SWAP,EASY_SEQUENTIAL --output benchmarks/results/planning_easy/m2.json

backend/.env is untouched. Outputs are in `backend/benchmarks/results/planning_easy/{controls,control-serialized,m0,m2}.*`
and the `.calls/` folders (exact messages and full raw answers). The per-attempt digest is `digest.md`
(`easy_digest.py`).

## Results — three separate questions

**1. Did the harness pass?** Yes, for plans and runtime. The hand-authored controls pass validation and complete
in sim_mock.

| Control | Plan | Runtime | Assignment | Timing |
|---|---|---|---|---|
| EASY_SIMPLE | ok | ok | husky1 | — |
| EASY_PARALLEL | ok | ok | D-006 husky1, A-037 husky2, inspection jackal1 | 3-way overlap **0.0 s**, peak 2 robots |
| EASY_SWAP | ok | ok | D-006 husky1, A-037 husky2, inspection jackal1 | 3-way overlap 0.027 s, peak 3 robots |
| EASY_SEQUENTIAL | ok | ok | inspection jackal1, A-037 husky1 | inspection `cb7226f4…` (jackal1) completed 14:41:52.631; pickup `38c2ce10…` (husky1) claimed 14:41:52.696; gap 0.064 s; stored path yes |
| EASY_PARALLEL serialized | ✘ `branches_independent` | ok | — | 3-way overlap 0.0 |

The two control runs show a **harness limitation**. In sim_mock each task lasts 0.1–0.7 s and the dispatcher
claims for one robot at a time, so a correct concurrent plan does not reliably show three robots at once (0.0 s
and 0.027 s in two runs). In sim_mock, three-way overlap does not tell a concurrent plan from a serialized one.
The plan check (`branches_independent`, `separate_cargo_groups`) is the discriminating evidence here.

**M0 (rule-based, no model), EASY_SIMPLE:** the parser accepted the "from … to …" text and the run COMPLETED on
husky1. Runtime is ok; `plan_first` does not apply because there is no model answer.

**2. Did the model produce a correct plan?** EASY_SIMPLE: yes (details below). The other three cases cannot be
judged, because of an infrastructure failure.

| M2 · c5_easy · facts on | 1st attempt | Validator | Retries | Executed |
|---|---|---|---|---|
| EASY_SIMPLE | correct: one group cargo_1, A-037 → dock (117 s, 3759 in / 424 out tokens) | accepted | — | husky1, COMPLETED, runtime ok |
| EASY_PARALLEL | **TIMEOUT** | — | 2 and 3: **TIMEOUT** | nothing; overlap **not measured** |
| EASY_SWAP | **TIMEOUT** | — | 2 and 3: **TIMEOUT** | nothing; overlap **not measured** |
| EASY_SEQUENTIAL | **TIMEOUT** | — | 2: answered (111 s); 3: **TIMEOUT** | nothing, no claims |

Of 10 model calls, 8 timed out. EASY_SEQUENTIAL's answer on attempt 2 put the inspection in its own group with
INSPECT, and made the A-037 robot's **first** NAVIGATE_TO and every later step wait for it: the dependency the
case asks for. It omitted the scout's NAVIGATE_TO before INSPECT_ZONE, so the validator rejected it ("must follow
NAVIGATE_TO 'box_a_009' with INSPECT in the same affinity_group"). Retry 3 then timed out.

**3. Did the dispatcher execute correctly?** For what ran (the controls, M0, and M2 EASY_SIMPLE): yes. There were
no capability violations, eligible robots were used, and the sequential order held, with task IDs and times
above.

## Why the timeouts are infrastructure, not model behaviour

During the M2 run the GPU generated about **5 tokens/s**; the first pilot ran at about 16 tokens/s. Evidence is in
`gpu-throttle-after-m2.txt`:
- current power limit 35 W (default 78 W);
- `SW Power Cap: Active` and `SW Thermal Slowdown: Active` at 47–49 °C;
- the card held in P5 at about 15 W under load;
- mains power connected, battery full.

`ollama ps` reported 100% GPU and CONTEXT 8192 before and after (`ollama-ps-log.txt`). The prompts were
3759–4124 tokens (Ollama `n_tokens` log), inside 8192.

No other client sent requests during the run (`ollama-requests-m2.txt`). The one earlier `/api/generate` at
14:23 UTC was not from this harness and came before it.

Answers of 420–480 tokens at 5 tokens/s take about 100 s plus prompt processing, which puts them at the
120 s limit.

## Open

- Restore GPU throughput, then rerun this same pilot once. Power limit and clocks are a system setting and need
  the user's decision.
- In sim_mock, three-way overlap cannot discriminate (see the controls). Options: longer sim_mock task
  durations, or judge concurrency from the DAG plus the order in which claims happen. This is a design decision
  for review.
- Not covered: generalization beyond these boxes, physical pick/place, Gazebo.

## Diagnostic: EASY_PARALLEL once at 360 s per call (user-chosen), 2026-12-09 18:25–18:30

Same model, c5_easy prompt, facts on and power settings (35 W cap, P5, SW power cap active; `diag-parallel-360/gpu-*.txt`).
One call answered in **270.7 s**: 3876 input and 1073 output tokens, prompt about 16 s at about 230 tokens/s,
then about 4.2 tokens/s generation, finished with no truncation. Raw answer: `diag-parallel-360/raw-answer.json`.

- First plan: **ok**, all twelve checks. A-037 is in cargo_1 and D-006 in cargo_2; the scout inspects the dock;
  only `a037_trip` waits for `scout_check`; both pickups and the scout are roots; D-006 is free.
- Validator: accepted on attempt 1, so no retry.
- Execution: COMPLETED; A-037 on husky1, D-006 on husky2, inspection on jackal1. The dock inspection was CLEAR
  (completed at 0.533 s) before `a037_trip` was claimed (0.559 s). No capability violations.
- Three-way overlap **0.125 s** (scout_go jackal1, a037_pickup husky1, d006_pickup husky2); peak 3 robots;
  makespan 1.02 s.

Caveats:
- One run, one case.
- The answer reuses the worked examples' names and shape (cargo_1/cargo_2, scout_go/scout_check, the gated trip).
  It shows the model can compose the two c5_easy examples for this request, not that it plans without them.
- The answer took 2.3× the 120 s budget, so at the current GPU state every multi-shipment case needs about
  270 s or more per call.
