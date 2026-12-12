# Tasks: C6 — Planning v2

Order (decided 2026-12-11): R0, then the features (F), then the robots (L). The full refactor (R1–R4) waits.
**Refactor on touch**: a feature that has to change a file over 100 lines splits that file first, in its own
step, and `bash tests/run_baseline.sh compare` must pass before the feature change goes in. Estimates are
working days.

## Phase R0 — safety net (done)

- [x] T001 Record the baseline in `runs/baseline/`: pytest pass/fail set, M0 on the twelve historical cases,
  CONTROL_PARALLEL / CONTROL_SEQUENTIAL on the four EASY cases (sim_mock), lint findings, pyright total
- [x] T002 `tests/run_baseline.sh record|compare` + `backend/scripts/baseline_digest.py` (stable digest);
  `tests/lib/services.sh` shared with `tests/run_backend.sh`; pyright added to the test image
- [x] T003 `regression_tests/test_file_size.py` + `c6_size_allowlist.txt` (39 files over 100 lines: 20 in `src/`,
  7 in `benchmarks/`, 12 tests); listed files may only shrink, stale entries fail
- [x] T004 `regression_tests/test_layers.py` + `c6_layer_allowlist.txt` (4 imports: two controllers import
  `tasks`, dispatcher and heartbeat import `models`)

## Phase F1 — compact commands (1 day)

- [x] T005 `stores/agents/compact/schema.py`: CompactStep (`id`, `do`, `box`, `at`, `after`) and CompactPlan
  (`summary`, `infeasible_reason`, `steps`); strict pydantic, unknown fields rejected
- [x] T006 `stores/agents/compact/expand.py`: CompactPlan → PlannedMissionDAG (US2 AC1, AC2); group per box,
  one group per inspection, capability from the command, implicit PICK/PLACE chain per box in list order
- [x] T007 `stores/agents/compact/rules.py` + `slots.py`: the checks of US2 AC4, as error strings for the planner's retry
- [x] T008 Tests: expansion of each command and of `after`; each AC4 rule rejects its mutation; hand-written
  compact plans of the four EASY cases expand to the control DAGs' shape, names aside (US2 AC3)
- [x] T009 Split `stores/agents/interpretation.py` (370), compare; then hook: with prompt variant `compact`, parse
  the answer as a CompactPlan, run the rules, expand, and hand the DAG to the existing validator

## Phase F2 — prompt and world state (1.5 days)

- [x] T010 Split `stores/agents/prompts.py` (293), compare; then the `compact` variant: static system message
  first, fleet, facts and mission after it (US3 AC1)
- [x] T011 Rack and level lookup in the facts section (US3 AC2), in a new small module
- [x] T012 Prompt test: the system message is byte-identical across missions; no expected answer in it
- [x] T012a `fleet_specs.json` by parts and a loader that derives capabilities (`CARRY`, `ARM`, `INSPECT`) and the
  flat specs (D12, US9 AC5); `TRANSPORT_HEAVY` replaced; re-record the baseline in the same commit
- [x] T012d Capability cards generated from the parts, in the static part of the prompt (US9 AC1)
- [x] T012b Live state kept by the backend: held box, current box place, shelf occupancy (US9 AC3), sim_mock
- [x] T012c Live state section at the end of the prompt (US9 AC2); size check (US9 AC4)

## Phase F3 — scenarios and first model run (1 day)

- [x] T013 Split `benchmarks/scenarios.py` (233) and the parts of `benchmarks/planning.py` (890) the new cases
  need, compare
- [x] T014 Rename the SWAP cases (US4 AC2); dev texts and expectations for S1–S6, S9 (US4 AC1)
- [x] T015 Run on Ollama: LLM old format vs compact, and M0, on the dev texts; check SC-002
- [x] T015b After the first run (runs/f3, SC-002 failed on correctness): compact system rules for the mistakes
  seen: the two kinds of waiting, an exchange as a rule (no worked example), "one of" means one box, a box's spot
  is its id, robots_that_can_carry (decided 2026-12-11, options a + b)
- [x] T015c Box facts of the compact prompt list robots_that_can_carry (or why none can), from the validator's own
  check (box_requirements, robot_meets_requirements); rerun LLM_COMPACT and compare with runs/f3
  Result (runs/f3-ab/notes.md): S3 0->3, S6/S9 off zero; 5 first answers end in JSON junk; SC-002 still FAIL

## Phase F4 — fair baseline and held-out set (1 day)

- [x] T015d JSON mode (decided by Claude 2026-12-11, night run): OPENAI_JSON_MODE asks the server for a JSON
  object; on for every LLM arm (runs/f3-json: compact first plans 9 -> 15 of 22, old 6 -> 7, SC-002 PASS).
  Before it, `build_llm` moved to `stores/llm/` (refactor step, graph.py may only shrink)
- [x] T015a dock and truck as the Sim has them (O5): in Sim shipping_dock.yaml a robot puts a box on the conveyor
  at drop-off S1 "LOAD" (-1.34, 24.36) and the conveyor carries it into the truck (cargo centre y 32.7); the
  topo `truck` node (0.16, 26.4) is no truck, only a point near staging S4. Decide what "to the truck" means
  (decided 2026-12-11: the conveyor LOAD point, S1; "dock" and "truck" both end there), change the topo graph, scenarios, expectations and controls to
  match, re-record the baseline; tested in T020 (sim_mock) and T023 (Gazebo)
  Done (night run): the `dock` node keeps its label and gains aliases "delivery truck", "truck" (grounding and
  the places list); the topo `truck` node is renamed `staging` ("dock staging area beside the conveyor", type
  dock), so the quarantine fallback to another dock still has a place; historical T2_02/T3_01/T3_02/T4_02 use
  `staging` where the truck was a second place, the rest use `dock`; gates that said "any delivery to the dock"
  name their box. Sim files unchanged (robots get coordinates); a topo regeneration from the Sim would bring
  `truck` back
- [x] T016 M0+ rules on the dev texts, one-day box, frozen by hash (US5 AC1). `benchmarks/rules/` + arm M0_PLUS
  (runs/m0plus-dev: 22/22 on the dev texts it was written against). S7/S8 rules come with F5; frozen (content
  hash, no commit yet) after F5, before the held-out set is written. Frozen: runs/freeze.md (sha256 bebbcdf6...)
- [ ] T017 Brief for outside writers; collect the held-out set; write expectations (US5 AC2). Two sets (O2,
  decided 2026-12-11): one written by Claude after the prompt and M0+ are frozen (after F5), one by the user and
  classmates later. Reported apart
  Claude's set done (night run, after the freeze): 20 cases HC_<kind>_<n> over S1-S9 on other boxes, racks and
  places (staging, home, zone centres; jackal-only boxes A-013, D-017), English, Egyptian Arabic, MSA, mixed,
  fragments: scenarios/heldout_claude*.py, expectations/heldout_claude.py (checked against the carrier check by
  test_heldout_claude.py), `HELDOUT=1 tests/run_f3.sh`. Brief for the classmates: heldout-brief.md. Open: the
  user's set

## Phase F5 — partial plans and pick failure (1 day)

- [x] T018 `rejected` + `COMPLETED_PARTIAL` (US6) and S7 texts. `Rejection {item, reason}` in the compact plan
  and PlannedMissionDAG; compact/rejections.py rejects a rejection a robot could carry (AC2, from the same
  carrier check as the prompt, moved to compact/carriers.py); models/mission_completion.py (split out of
  MissionModel first) ends a mission with plan.rejected as COMPLETED_PARTIAL; S7 texts in
  scenarios/ladder_f5.py; the plan verdict checks `rejected:<box>`
- [x] T019 Fault `pick_fail`; supervisory on it with mission context (US7) and S8 texts. benchmarks/faults.py
  (split out of runtime.py first): the first WAIT_FOR_LOAD fails once, NOT_REACHABLE; the dispatcher keeps a
  pick's own reason; the DAG supervisory path already sends the mission text and plan (_triage_dag); M0+
  answers it by rule (RETRY, then ESCALATE). S8 is graded on whichever of the two boxes the plan moves

## Phase F6 — report (0.5 day)

- [x] T020 Full run: every arm × every kind × dev and held-out; report (US5 AC3, SC-003, SC-004)
  runs/f6-report.md (night run, Claude's held-out set; 48 cases × 4 arms, raw calls in f6-full/calls.tar.gz). Rerun
  with `HELDOUT=1` once the user's set is in

## Phase L — robots (3 days, after the F6 report)

- [x] T021 PICK / PLACE over rosbridge to `go_to.py` + `pick.py`, statuses back to the backend (US8)
  Code done (night run), Gazebo in T023: Sim `warehouse_gripper/scripts/pick_bridge.py` (launched with the
  fleet) takes JSON requests on /pick_request, drives the last metres to the `shelf_` place with go_to.py (as
  tests/run_robots.sh does), runs pick.py and answers STARTED, then pick.py's status, on /pick_result. Backend:
  `stores/ros/pick_store.py` (own WebSocket, resends until STARTED), `tasks/cargo.py` (the WAIT_FOR_LOAD /
  UNLOAD branch out of dispatcher.py: CARRYING / PLACED / PLACED_BADLY complete the task, PLACED_BADLY with
  cargo_verified false; any other status is a "pick" failure for the supervisory step). Setting ROBOT_CARGO
  (off by default: sim_mock keeps the pause)
- [x] T022 `pick.py --spot` for named spots: `--place --spot <box>` puts the box onto that box's shelf spot (only
  offsets within 6 cm of it, from its `shelf_` place); a PLACE at a box node asks for it
- [x] T022a PICK of a box that an earlier mission moved goes to its live place: expand_plan / read_compact take
  `moved` from helpers.live_state; the pick bridge then picks where the robot stands. No effect in sim_mock
- [x] T023 Gazebo run of S1, S5, S6 with husky2 and jackal1 (husky1 stays out until its carry failure is fixed)
  Done 2026-12-11 (runs/gazebo-l.md; `tests/run_gazebo_l.sh`, headless, one run each; S5 as EASY_SEQUENTIAL).
  LLM 2/3 runs right (S1, EASY_SEQUENTIAL), M0+ 1/3 (S1). Failures: jackal1 stalled once on the aisle (robot);
  S6 needs two husky carriers, and the dispatcher lets a robot holding a box start another pick (system); the LLM's
  S6 plan wrong as in F6 (model, caught by the validator). husky1 (in MAINTENANCE) is parked at jackal_drop_2 first:
  after the smoke drive it stood on the aisle every case uses

## Deferred — full refactor (about 2–3 days, needs O1 for R3)

- [ ] T024 R1/R2: split the remaining files over 100 lines in place (`RosBridgeStore.py`, `dispatcher.py`,
  `TaskModel.py`, the other models and stores, `heartbeat.py`, `main.py`, controllers, rest of `benchmarks/`)
  Night run, part 1 (each split behaviour-preserving, suite + compare after): now fit: MissionController,
  RobotController (TYPE_CHECKING for the dispatcher type), MissionModel (+ mission_cancellation, mission_plan),
  RobotModel (+ robot_status, robot_telemetry), graph.py (+ routes.py: routing and edges), main.py (+ lifespan.py,
  fleet_services.py: root wiring files), execution.py (+ steps.py, replan.py), supervisory.py (+ triage_dag,
  triage_simple, side_effects), worker.py (+ worker_loops, worker_events, worker_sweeps, worker_main,
  failure_event), TopoGraphStore (base + routing, segments, locations mixins), RedisStore (+ lua,
  base, segments). Shrunk: heartbeat.py 197 -> 117 (+ periodic.py, quarantine.py), TaskModel 728 -> 576
  (+ task_failures, task_queries), dispatcher.py 741 -> 739 (tasks/cargo.py). Left: RosBridgeStore, dispatcher,
  TaskModel (two methods over 100 lines must be broken up first), validator, dag_recovery, box_catalog
  (a split grew five allowlisted importers by one import line each: reverted), heartbeat, benchmarks/
  Layer allow-list: empty (the three type-only imports moved under TYPE_CHECKING)
- [ ] T025 R3: move into the MVC layers (planning → `controllers/planning/`, LLM → `stores/llm/`, worker →
  `tasks/`, dispatcher decisions → `controllers/dispatch/`); controllers stop importing `tasks/`
- [ ] T026 R4: split test files over 100 lines; `test_stress_failures.py` untouched
- [ ] T027 Both allow-lists empty; `stores/agents` removed

## Total

F 6 days · L 3 days · deferred refactor 2–3 days.
