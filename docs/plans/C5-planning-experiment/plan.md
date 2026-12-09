# Implementation Plan: C5 — Warehouse planning experiment

Spec: `spec.md`. Constitution: one feature, one local commit, additive, stop for review; no push.

## Decisions

| # | Decision | Why |
|---|---|---|
| D1 | Box facts: `interpretation.box_facts(text)` reuses `TopoGraphStore._BOX_MENTION` and `helpers.box_catalog.find_box`; `prompts.build_interpretation_messages(..., box_facts=None)` adds one section only when facts are given | Same mention rule as retrieval; with facts off the prompt is byte-identical to today's |
| D2 | Facts on by default (`make_interpretation_node(box_facts=True)`, `build_graph(box_facts=True)`); benchmark flag `--box-facts off` for the baseline arm | Production gets the facts; the switch lives in the benchmark |
| D3 | Facts rendered per attempt inside `plan_dag` (the same call path as validator retries); the benchmark's `MeasuredLLM` records the exact messages of every call | The trace shows what the model saw, at the prompt boundary; no new graph state |
| D4 | `benchmarks/planning.py`: fixture facts, per-case expectations, evaluator (plan / runtime / parallelism), control DAGs, scripted planner. Imported only by `benchmarks/` and tests | Ground truth never reaches `src/` |
| D5 | `Scenario.opt_in`; `PLANNING_SCENARIOS` separate from `SCENARIOS`; the runner's default stays the twelve; explicit IDs may name either | Historical selection, files and SR unchanged |
| D6 | Configs `CONTROL_PARALLEL` / `CONTROL_SEQUENTIAL`: a scripted planner returns the hand-authored DAG through the real validator, graph and dispatcher | Harness control and sequential makespan baseline in the same setup |
| D7 | Full raw text and messages per call go to a side artifact (`<output stem>.calls/…json`); the results JSON keeps the 4,000-character `raw` | Bounded summary, complete evidence |
| D8 | Overlap = max over triples of tasks on three distinct robots of min(completed) − max(claimed), > 0 | Strict common interval, names the tasks |
| D9 | Robot assignment, dispatcher order and reservations unchanged | Measured, not tuned |

## Files

`src/stores/agents/{interpretation,prompts,graph}.py`; `benchmarks/{scenarios,planning,runtime,trace,run_benchmark}.py`;
`regression_tests/test_planning_experiment.py`.

## Verification

Mutation table, prompt check, controls in sim_mock on disposable PostgreSQL/Redis, full suite, M0 twelve cases
unchanged; pilot with the approved local model, shown to the user before measured runs.

## Iteration 2 — easy boxes

| # | Decision | Why |
|---|---|---|
| E1 | `EASY_SCENARIOS` in scenarios.py, opt-in; `EASY_FIXTURE_FACTS` in planning.py, checked against the Sim YAML, catalog, fleet eligibility and topo | Boxes must satisfy both sources; drift fails a test |
| E2 | `prompts.PLANNER_PROMPT_VARIANTS = ("default", "c5_easy")`, threaded `make_interpretation_node` → `build_graph` → `run_case` → `--planner-prompt` | Easy-only behaviour stays in the experiment; production unchanged (byte-identity check in runs/easy-pilot) |
| E3 | c5_easy retry reads `state["dag_candidate"]` (the rejected candidate) and dedupes errors | The T012 retries repeated identical messages |
| E4 | `Expectation.start_after` / `eligible`; group-wide first-work gating; `_sequence_evidence`; `evaluate_parallelism.measured` | Sequential must hold in the plan and in the log; serial-by-chance is not proof |
| E5 | `trace.task_rows` records `task_id` | The sequential evidence names task IDs |
| E6 | Same dispatcher policy; no scenario-ID logic in the system path | The model must produce the dependencies |
