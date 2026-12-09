# Tasks: C5 — Warehouse planning experiment

## Phase 1 — fixtures, evaluator, controls (no model)

- [x] T001 Fixture facts frozen in `benchmarks/planning.py` with a drift test against the catalog, fleet and topo
- [x] T002 PLAN_* scenarios (opt-in) in `benchmarks/scenarios.py`; runner default unchanged
- [x] T003 Evaluator: semantic plan checks (first raw plan and accepted DAG), infeasible verdict and detection
- [x] T004 Runtime and parallelism verdicts (overlap triple, peak, makespan)
- [x] T005 Control DAGs (parallel, sequential) and CONTROL_* configs with a scripted planner
- [x] T006 Tests: known-good passes; mutations (C-001, no gate, wrong shipment, serialized, sequential-complete,
  timeout rejection) fail the named check; infeasible checked before any claim
- [x] T007 Box facts in the prompt (interpretation/prompts/graph); switch; prompt check test (candidates present,
  no expected answers, facts in retries)
- [x] T008 Trace: messages + full raw per call to a side artifact; task rows; first plan; accepted plan
- [x] T009 Controls run in sim_mock (DB) — SC-002
- [x] T010 Gates: ruff/format/pyright on touched files, full suite, M0 twelve cases unchanged

## Phase 2–3 — model runs (approved: local Ollama qwen2.5:7b-instruct only)

- [x] T011 Start Ollama (GPU, volume c4-ollama-models, 127.0.0.1:11434, context 8192), check model, warm up
- [x] T012 Pilot: one run per case × {M0, M1, M2} × {facts on, facts off}, `--llm-timeout 120`; show first plan,
  validation and execution to the user; STOP
- [ ] T013 (after user go) five measured runs per case/configuration; sequential control makespans

## Phase 4 — packet

- [ ] T014 REVIEW_PACKET.md: changed files, commands, artifacts, per-case verdicts, one DAG + timeline, earliest
  failed condition per miss; infrastructure / model / validator / dispatch / traffic separated
- [ ] T015 One local commit (no push)

## Iteration 2 — easy boxes (stop after one pilot)

- [x] T101 Cross-check boxes (YAML, catalog, fleet, topo); EASY_FIXTURE_FACTS + drift test
- [x] T102 EASY_* scenarios (opt-in) and expectations; controls (known-good, serialized)
- [x] T103 Evaluator: separate groups, start_after (group-wide), sequence evidence, eligible robots, "not measured"
- [x] T104 c5_easy prompt variant (examples, units, groups, waiting kinds, retry with previous candidate); default byte-identical
- [x] T105 Tests: drift, mutations (SC-101), prompt content and leakage, controls in sim_mock (SC-102)
- [x] T106 Gates: ruff/pyright on touched files, full suite
- [x] T107 (M2 8/10 calls timed out: GPU power-capped; see runs/easy-pilot/README.md) Pilot: warm-up + ollama ps; M2 c5_easy facts on × 4 EASY; M0 × EASY_SIMPLE; controls; new output dir
- [x] T108 Reviewer packet runs/easy-pilot/README.md; diff; reproduction command; STOP for review (no push, no repetitions)
