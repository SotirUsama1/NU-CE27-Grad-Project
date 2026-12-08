# CyberScape phase status

Phase numbers below are Track B (B2, B2.5, B3, B4). Track A (backend foundation, A1-A7) is complete; Track C is next. The current plan is in `docs/ROADMAP.md`.

The Phase 2 audit and Phases 2.5, 3, and 4 are complete. The protected-file diff is empty, and `backend/regression_tests/test_stress_failures.py` is byte-identical to the starting version. Verification used mock Nav2 and kept the existing operational PostgreSQL database separate.

The final Pyright check reported zero errors for backend source, the benchmark package, and added regression files. The full pytest gate passed 230 tests. The only skip was the ROS `action_msgs` test.

The live `sim_mock` pass completed all 36 cases with model `nvidia/nemotron-3.5-super-vl:free` and a 30-second limit per call. It recorded 30 TimeoutError events. The live scores include those outcomes.

For existing databases, apply the idempotent migration with `psql "$DATABASE_URL" -f backend/sql/schema.sql`.

## Commits

`git log --oneline 71a1c85..HEAD` lists the complete series. The Phase 4 commit is the commit containing this entry.

```text
f188551 Phase 3: validate and apply closed-loop DAG recovery
77ae711 Phase 2.5: enforce attribute-aware fleet eligibility
7bc1841 Audit and finalize Phase 2 planner verification
04b2af3 Implement Phase 2 grounded LLM mission DAG planning
9a07e50 Allow concurrent claims across mission DAG branches
```

## Verification ledger

- [x] Phase 2 audit. Existing implementation `04b2af3`, based on the claim-lock fix `9a07e50`. Targeted retrieval, live world state, strict models, all six validator rules, exact corrective feedback, and the deterministic branch reviewed. Audit commit `7bc1841`. Files changed in the audit commit are this ledger only. Pyright reported zero errors for backend source and the DAG regression files. Pytest recorded 218 passed, 1 skipped (ROS action_msgs). Four Git-ignored local tests in `backend/tests/test_db.py` and `backend/tests/test_langgraph.py` were updated in the working directory to exercise the scoped claim lock and the current DAG interface.
- [x] Phase 2.5. Commit `77ae711`. Updated `schema.sql`, robot model/API, task claims, planner schema and prompt, DAG validator, and `test_fleet_specs.py` / `test_dag_planner.py`. Pyright reported zero errors for backend source and the DAG/fleet regression files. Pytest recorded 222 passed, 1 skipped (ROS action_msgs). Existing robot rows receive an empty specs object from the migration. Explicit specs can be supplied at registration.
- [x] Phase 3. Commit `f188551`. Updated `MissionModel.py`, `TaskModel.py`, the agent graph/state/validator/prompt/supervisor/executor/worker, and added `dag_recovery.py` and `test_dag_recovery.py`. Pyright reported zero errors for backend source and new regression files. Pytest recorded 226 passed, 1 skipped (ROS action_msgs). Recovered failures retain FAILED status for audit and are ignored for completion only when the atomic PATCH_DAG event is in the mission history.
- [x] Phase 4. Commit containing this entry. Added the `backend/benchmarks` package and live JSON, Markdown, and CSV, updated the agent graph/planner/validator options and `backend/pyproject.toml`, and added `test_benchmarks.py`. Pyright reported zero errors for backend source, the benchmark package, and new regression files. Pytest recorded 230 passed and 1 ROS skip. Both scripted ablations and all 12 baseline cases ran through mock Nav2.

## Live sim_mock ablation

[JSON](backend/benchmarks/results/ablation_sim_mock_live.json) · [Markdown](backend/benchmarks/results/ablation_sim_mock_live.md) · [CSV](backend/benchmarks/results/ablation_sim_mock_live.csv)

| config | cases | SR | GCR | DSR | RU | Exe | VCR | EscR | LLM_Calls | Total_Tokens | Plan_Latency_ms | Makespan_s | capability_violations |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0_RULE_BASED | 12 | 0.333 | 0.375 | 0.417 | 0.167 | 1.000 | 0 | 0.000 | 0 | 0 | 7.277 | 0.033 | 0 |
| M1_LLM_OPEN_LOOP | 12 | 0.333 | 0.375 | 0.417 | 0.167 | 0.917 | 0 | 0.000 | 1 | 3427.250 | 20582.921 | 0.033 | 0 |
| M2_CYBERSCAPE_FULL | 12 | 0.333 | 0.396 | 0.417 | 0.250 | 0.368 | 2 | 0.200 | 2.833 | 1788.833 | 70613.410 | 5.057 | 0 |
