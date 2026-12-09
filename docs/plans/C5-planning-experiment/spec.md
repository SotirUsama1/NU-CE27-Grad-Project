# Feature Specification: C5 — Warehouse planning experiment (cargo choice and minimum ordering)

**Feature dir**: `docs/plans/C5-planning-experiment/` · **Created**: 2026-12-09 · **Source**:
`docs/plans/warehouse-planning-experiment-brief.txt` · **Starting state**: `devvv2` at `93cfa53`, no tracked
changes (`runs/starting-state.txt`). Scoped Track C planning/benchmark experiment beside C2b/C4; physical
pick/place is C3.

## Question

1. Can the configured LLM, given the warehouse and fleet facts, choose feasible cargo and express the minimum
   necessary ordering for a three-robot mission (semantic plan)?
2. Can the existing backend validate that plan and run the permitted branches concurrently (runtime)?

The LLM chooses cargo, goals, capabilities, affinity groups and dependencies; the dispatcher chooses robots from
the live queue. A valid JSON answer, a COMPLETED status and "three robots claimed at some time" answer
different questions and are scored separately.

## Fixture facts (verified 2026-12-09 against the checkout; frozen in code with a drift test)

| Box | Mass | Shelf | Depth × width | Eligible (TRANSPORT_HEAVY, real fleet) |
|---|---|---|---|---|
| C-001 (`box_c_001`) | 8 kg | level 2 | 0.78 × 0.60 m | none (husky depth limit 0.50 m) |
| C-107 (`box_c_107`) | 8 kg | off-rack | – | husky1 only (10 kg; husky2 5 kg) |
| A-037 (`box_a_037`) | 2 kg | level 2 | 0.40 × 0.50 m | husky1, husky2 |

jackal1 has INSPECT. "shipping dock conveyor" → `dock`, "delivery truck" → `truck`. C-107's physical
reachability is a C3 question.

## User Stories

### US1 — The planner sees the facts it needs (P1)

The planner prompt gains a compact record for every box the mission text names (including alternatives and
boxes hidden by the retrieval cap): canonical ID, label, mass (kg), on-shelf/off-rack, and for a shelf box its
level, depth and width (m). Unknown values stay explicit (null). Nothing else from the catalog is added.

- AC1: For each PLAN_* text the rendered messages contain records for exactly the named boxes.
- AC2: The messages contain no case ID, expected answer, robot assignment, scoring term or mutation.
- AC3: The records reach every planner attempt (first and validator retries) and the benchmark trace keeps the
  exact messages the model received.
- AC4: A benchmark-only switch removes the records (baseline arm); everything else in the prompt is unchanged.

### US2 — Opt-in planning scenarios with an independent evaluator (P1)

Four opt-in cases (PLAN_SIMPLE, PLAN_PARALLEL, PLAN_SWAP, PLAN_INFEASIBLE, texts verbatim from the brief),
selectable only by explicit ID; the twelve historical cases, their default selection, files and SR stay as they
are. A benchmark-only evaluator scores the first raw plan and the accepted DAG by meaning (grounded targets,
cargo identity, groups, transitive reachability), not by step names or order.

- AC1: Semantic success requires: the feasible candidate chosen and the infeasible one never picked up or
  delivered; exactly the requested deliveries; pickup/load/trip/unload of one box in one affinity group with
  matching identity; the inspection at the requested node, before (transitively) the requested loaded trip and
  only that one; the load before that trip; the three starting activities independent (no path between the two
  cargo chains, inspection not before a pickup, the other shipment free of the inspection).
- AC2: Serializing the mission, attaching the inspection to both shipments, choosing C-001, dropping or
  misplacing the inspection prerequisite each fail a named check.
- AC3: PLAN_INFEASIBLE succeeds only as a reasoned rejection naming C-001 and the depth (or its measured
  value), with zero dispatched steps and no substitute box; timeout, parse error or generic rejection fail.
  Detection is reported as first response / validator / later attempt.
- AC4: The evaluator never feeds the planner, validator or dispatcher.

### US3 — Runtime and parallelism scored independently (P1)

- AC1: Runtime correctness: both correct shipments COMPLETED, 0 capability violations, a CLEAR inspection
  completed before the gated loaded trip was claimed, and the capability-forced robot IDs in the task rows.
- AC2: Requested parallelism: a strictly positive common interval of claimed→completed windows of three
  distinct robots; report the overlapping tasks and the duration, peak robot count, makespan. With this fleet
  three-way requires husky1 on C-107, husky2 on A-037, jackal1 inspecting.
- AC3: Correct tasks completed one after another (no common interval) fail parallelism even with COMPLETED.
- AC4: Per-case verdicts `plan`, `runtime`, `parallelism` are added; historical metrics unchanged. Plan and
  execution results are reported separately when FIFO claims or reservations serialize a valid DAG.

### US4 — Trace (P2)

Per attempt: full raw model text and the exact messages (no secrets) in a benchmark artifact; bounded console
summary; validator errors, retry count, accepted grounded plan, task rows (robot, target, item, group,
claimed/completed, inspection result). Evidence is captured before the harness clears its rows. A model
timeout is a measured outcome; missing services/credentials/model are infrastructure blockers and never a pass.

### US5 — Controls and runs (P2)

- Harness controls: hand-authored known-good DAGs (parallel) and the same work with sequential dependencies,
  through the real validator and sim_mock dispatcher, selectable as configs.
- Pilot: one sim_mock run per case and configuration with the user-approved local model (Ollama
  `qwen2.5:7b-instruct`, `--llm-timeout 120`), shown to the user before five measured runs.

## Requirements

- **FR-001** Box facts as US1, built from `helpers/box_catalog.py` and the existing name resolution.
- **FR-002** Facts on by default in the planner (production); `build_graph(box_facts=False)` and a benchmark
  flag turn them off.
- **FR-003** PLAN_* scenarios opt-in; default selection and historical outputs unchanged.
- **FR-004** Evaluator per US2/US3 in `benchmarks/`, never imported by `src/`.
- **FR-005** Trace per US4; the 4,000-character console/raw summary stays, the full text goes to a side file.
- **FR-006** Control configs for hand-authored parallel and sequential DAGs.
- **FR-007** No case ID, expected answer or scoring term in any model message; prompt not tuned to these IDs.
- **FR-008** Robot assignment and physical picking unchanged.

## Success Criteria

- **SC-001** Mutation table: every listed mutation fails the named check; the known-good DAG passes all.
- **SC-002** Controls: the parallel control DAG validates, completes in sim_mock with plan, runtime and the
  observed overlap reported; the sequential control completes with no three-way overlap.
- **SC-003** Prompt check: all named candidates present, no expected answers.
- **SC-004** Full backend suite: 0 failures, only the two known skips; historical twelve-case M0 unchanged.
- **SC-005** Pilot and measured results under new paths, with n/N per verdict, or an explicit
  infrastructure-blocked record.

## Assumptions / out of scope

- sim_mock only; WAIT_FOR_LOAD/UNLOAD are timed waits and INSPECT_ZONE checks arrival and blocked state. A
  physical claim needs C3 (grasp/release evidence).
- GPU access for Ollama currently fails (driver/library mismatch; `runs/starting-state.txt`).

---

## Iteration 2 — easy boxes (2026-12-09)

The T012 pilot (runs/pilot/README.md) produced no executable PLAN_PARALLEL/PLAN_SWAP plan: every plan kept the
infeasible C-001 and put all cargo in one affinity group. New question: given feasible, explicitly named boxes,
can the LLM tell which tasks may run together, which shipment waits for inspection, and when one robot must
finish before another starts?

- **FR-101** Four opt-in missions, selected by ID only: EASY_SIMPLE, EASY_PARALLEL, EASY_SWAP, EASY_SEQUENTIAL
  (texts verbatim from the user's brief). Boxes: A-037, D-006 (cargo, husky level 2), A-009 (inspection place,
  jackal level 1), each in Sim `shelf_easy_boxes.yaml` AND the backend catalog, fleet profiles and topo map.
- **FR-102** A benchmark-only planner prompt variant `c5_easy`: easy-box worked examples (A-004, D-038, not
  evaluation boxes), units and shelf levels, one affinity group per box, the two kinds of waiting, and retries
  that show the previous candidate compactly with deduplicated errors. The default prompt stays byte-identical.
- **FR-103** The evaluator judges PARALLEL/SWAP (separate cargo groups, the right gated shipment, the other free,
  branches independent) and SEQUENTIAL (every step of the waiting robot's group, first navigation included,
  after the inspection; at runtime: stored dependency path, different robots, first claim >= inspection end,
  with task IDs, robots and times). "Not measured" when nothing ran.
- **SC-101** Mutations fail their named check: missing sequence dependency (even with ordered timestamps),
  gating only loading or the loaded trip, a swap still gating the dock, serialized or merged shipments.
- **SC-102** Hand-authored controls validate and execute in sim_mock before any model result is attributed.
- **SC-103** One pilot: M2 + facts + c5_easy on the four EASY cases, M0 on EASY_SIMPLE; then stop for review.

Out of scope: C-001/C-107, unknown boxes, infeasible cases, Gazebo picking, the full inventory, five repetitions.
