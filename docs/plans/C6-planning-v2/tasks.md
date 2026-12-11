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

- [ ] T013 Split `benchmarks/scenarios.py` (233) and the parts of `benchmarks/planning.py` (890) the new cases
  need, compare
- [ ] T014 Rename the SWAP cases (US4 AC2); dev texts and expectations for S1–S6, S9 (US4 AC1)
- [ ] T015 Run on Ollama: LLM old format vs compact, and M0, on the dev texts; check SC-002

## Phase F4 — fair baseline and held-out set (1 day)

- [ ] T016 M0+ rules on the dev texts, one-day box, frozen by hash (US5 AC1)
- [ ] T017 Brief for outside writers; collect the held-out set; write expectations (US5 AC2)

## Phase F5 — partial plans and pick failure (1 day)

- [ ] T018 `rejected` + `COMPLETED_PARTIAL` (US6) and S7 texts
- [ ] T019 Fault `pick_fail`; supervisory on it with mission context (US7) and S8 texts

## Phase F6 — report (0.5 day)

- [ ] T020 Full run: every arm × every kind × dev and held-out; report (US5 AC3, SC-003, SC-004)

## Phase L — robots (3 days, after the F6 report)

- [ ] T021 PICK / PLACE over rosbridge to `go_to.py` + `pick.py`, statuses back to the backend (US8)
- [ ] T022 `pick.py --spot` for named spots
- [ ] T022a PICK of a box that an earlier mission moved goes to its catalog spot (expand.py targets the box id);
  use its live place (helpers.live_state) instead. No effect in sim_mock
- [ ] T023 Gazebo run of S1, S5, S6 with husky2 and jackal1 (husky1 stays out until its carry failure is fixed)

## Deferred — full refactor (about 2–3 days, needs O1 for R3)

- [ ] T024 R1/R2: split the remaining files over 100 lines in place (`RosBridgeStore.py`, `dispatcher.py`,
  `TaskModel.py`, the other models and stores, `heartbeat.py`, `main.py`, controllers, rest of `benchmarks/`)
- [ ] T025 R3: move into the MVC layers (planning → `controllers/planning/`, LLM → `stores/llm/`, worker →
  `tasks/`, dispatcher decisions → `controllers/dispatch/`); controllers stop importing `tasks/`
- [ ] T026 R4: split test files over 100 lines; `test_stress_failures.py` untouched
- [ ] T027 Both allow-lists empty; `stores/agents` removed

## Total

F 6 days · L 3 days · deferred refactor 2–3 days.
