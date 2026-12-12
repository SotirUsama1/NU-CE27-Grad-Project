# Tasks: C7 — Cargo-aware dispatch

Order: US1, then US2 (it closes the deadlock that US1 alone could cause with one carrier, plan D4), then US3,
then Gazebo. **Refactor on touch**: each "split" task comes first, in its own step, and
`bash tests/run_baseline.sh compare` must pass before the feature change. A new test file means `record`, with
the reason written down. A checkpoint (`refs/c6-night/NAME`, not a commit) follows each phase. No commits unless
the user asks.

## Phase 0 — checks before code

- [x] T001 Confirm that `sequence_order` follows each cargo group's chain in DAG missions, compact (`expand.py`)
  and M0+ alike (plan D2); if not, write the D2 clause on `depends_on`
  Result: yes. A new mission's numbers come from the validator's dependency sort, and each group is strictly
  ordered (`validator.py` 322-383). PATCH_DAG adds new steps after the largest number, sorted, and kept steps
  cannot depend on them (`dag_recovery.py` 164-288). D2 stays on `sequence_order`
- [x] T002 Run `bash tests/run_baseline.sh compare` on today's tree; it must be clean before anything changes
  Result (2026-12-11): pytest, bench, pyright the same, no new lint (458 passed + 1 known failure, 20 bench)

## Phase US1 — one box per robot (P1)

- [x] T003 Split: move the claim query text out of `models/TaskModel.py` into `models/claim_sql.py`, with no
  change to the SQL; compare; shrink the allowlist entry
  Done: `claim_sql.py` (query, group lock, conflict, update) and `eligible_sql.py` (ROBOT_ELIGIBLE_SQL);
  TaskModel 576 -> 473; compare same
- [x] T004 `CARGO_BUSY_SQL` in `claim_sql.py` (plan D1, D2), joined to the claim's DAG branch
  Done: `models/cargo_busy_sql.py`, one fragment in the DAG branch of CLAIM_SQL
- [x] T005 `regression_tests/test_cargo_claim.py`, cases 1–6 of the plan (one carrier, two carriers,
  inspection, mid-group RETRY, park-and-repick, canceled mission); record
  Done: split into `cargo_trips.py` (helpers), `test_cargo_claim.py`, `test_cargo_claim_release.py`; with the
  clause switched off the one-carrier order and the RETRY tests fail
- [x] T006 sim_mock order test for L_S6_1's plan with one carrier: go, load, go, unload before the other box's
  go (US1 AC3)
  Done: `test_cargo_claim_swap.py` on M0+'s swap plan, validator-ordered. With one carrier the swap cannot
  finish (D4): the robot picks A-037 and stops; without the clause it does a go, d go, a load, as in Gazebo.
  Spec AC3 has a note. Two carriers finish it
- [x] T007 Compare: m0, control-parallel, control-sequential and the C6 dev cases unchanged (US1 AC4);
  checkpoint `c7-us1`
  Done: pytest only the 8 new tests, bench/lint/pyright same; recorded; checkpoint `c7-us1` (9c59ae2)

## Phase US2 — reject plans that need more carriers than there are (P1)

- [x] T008 Split: move `robot_meets_requirements`, `_number` and `_shelf_ok` from `stores/agents/validator.py`
  to `stores/agents/robot_match.py`; update the six importers; compare; shrink the allowlist entry
  Done: `robot_match.py`; validator 460 -> 411 (ruff format re-wrapped three old lines); the three tests keep
  importing it from the validator (one line each, the allowlist only shrinks); compare same
- [x] T009 `stores/agents/cargo_holding.py`: segments, "waits while holding", reachable sets, matching
  (Kuhn's algorithm), the two reason texts (plan D4, D5)
  Done: `cargo_segments.py` (trips, waits, `cargo_group` moved here) and `cargo_holding.py` (matching, reasons).
  Refined while writing: a wait counts only when the waiting trip can start first in the validator's order, or in a
  cycle; otherwise a swap through a free spot would need two robots
- [x] T010 Call it from `validate_dag` with the `active` set and `eligible`; `validator.py` ends no longer than
  it was before T008
  Done: runs only when the plan has no other error; validator ends at 408 lines
- [x] T011 `regression_tests/test_cargo_holding.py`, cases 1–6 of the plan; record
  Done: 5 tests (the 3-box cycle uses A-042: A-009 is on level 1, only jackal1 reaches it)
- [x] T012 Benchmark expectation: L_S6_1 with husky1 in MAINTENANCE is REJECTED with the swap reason, M0+ and
  LLM, in sim_mock (SC-001 before Gazebo)
  Done (runs/t012-sim): M0+ REJECTED with "Swapping A-037 and D-006 needs 2 robots ...; only husky2 can now",
  verdict ok. LLM REJECTED too, nothing dispatched, but on its own wrong PLACE steps (C6 spot rule), before the
  new check: verdict not ok, as in C6. `test_gazebo_cases.py` updated: L_S6_1's expectation is now the rejection
- [x] T013 Compare; each changed verdict is checked by hand and reported to the user before going on (plan
  R1); checkpoint `c7-us2`
  Done: compare = only new tests. The 48 F6 cases again (runs/t013-f6again/compare.txt): M0+ identical
  (40/40/40); LLM accepted 31 -> 31, run 35 -> 35, first plan 31 -> 30 (S6_2: the model answered differently
  and broke the C6 spot rule, not the new check). No verdict changed by C7. US2 shares checkpoint `c7-us3`

## Phase US3 — recover a stuck drive before the retry (P2)

- [x] T014 Sim: `warehouse_navigation/scripts/unstick.py` (clears the costmaps, then escapes when inside the
  keep-out zone, then prints one JSON line); `pick_bridge.py` mode `unstick`; check it by hand in the fleet
  container on a robot parked against a rack (plan D6)
  Done (runs/t014-unstick): direct, both costmaps cleared, 4 s; through the bridge STARTED then RECOVERED in
  about 10 s. At shelf_box_a_009 jackal1 was not inside the keep-out zone, so the escape move itself (navigator.py,
  unchanged, used by go_to.py) did not run here
- [x] T015 Split: move the failure dict built in `Dispatcher._execute_claimed_task` into
  `tasks/drive_failure.py: failure_from_result()`; compare; shrink the allowlist entry
  Done together with T016 (one compare): `tasks/drive_failure.py: failure_from_result()`; dispatcher 739 -> 729
- [x] T016 `recover_stalled_drive()` in `drive_failure.py`: when (D7), the PickStore call, `failure["recovery"]`;
  settings `NAV_STALL_RECOVERY` and `NAV_STALL_RECOVERY_TIMEOUT_S` (D8)
  Done: runs inside `_execute_claimed_task` before the failure is recorded, result in `values["recovery"]`
  (the worker copies `values`; a top-level key would be dropped); a log line per recovery
- [x] T017 The triage context shows the recovery (`triage_dag.py` / the supervisory prompt input), with no
  change to the frozen planner prompt
  Done without code: the supervisory prompt gets the whole failure_context as JSON, `values` included
- [x] T018 `regression_tests/test_drive_recovery.py`; fault kind `nav2_stall_once` and a sim_mock case with a
  fake recoverer: recovery, RETRY, COMPLETED (US3 AC3, D9); record
  Done: `test_drive_recovery.py` (8 tests, one through the database). Fault `nav2_stall_once`, case
  STALL_EASY_SIMPLE, `benchmarks/sim_picker.py`: sim_mock M0+ run = stall, RETRY, COMPLETED (runs/t018-stall);
  the benchmark trace does not keep the failure, so the recovery itself is shown by the tests
- [x] T019 Compare; checkpoint `c7-us3`
  Done: compare = only the 13 new tests; recorded; checkpoint `c7-us3` (ad205d3)

## Phase G — Gazebo (both planners, husky1 parked in MAINTENANCE as in C6 T023)

- [x] T020 L_S6_1: REJECTED with the US2 reason, no robot moves (SC-001)
  Done (runs/gazebo.md): M0+ REJECTED with the swap reason, nothing dispatched. LLM REJECTED, nothing
  dispatched, but on its own wrong plan (C6 spot rule) before the new check, as in sim_mock
- [x] T021 L_S1_1 once per planner: COMPLETED (SC-003)
  Done: COMPLETED for both planners (husky2 go, load, go, unload)
- [x] T022 L_EASY_SEQUENTIAL three times per planner: COMPLETED, or ESCALATED with the recovery in its context
  (US3 AC4)
  Done after the reboot: 6/6 COMPLETED. husky1's parking spot moved to packing_station_1 (it blocked husky2), the
  recovery widened (D7a); jackal1 stalled twice in seq-3 M0+ and was recovered (runs/gazebo.md)
- [x] T023 `runs/gazebo.md` with the results, the fleet logs and what is left; an Arabic summary for the user;
  checkpoint `c7-gazebo`
  runs/gazebo.md has every run (L_S6_1, L_S1_1, L_EASY_SEQUENTIAL ×3 per planner). Baseline compare after D7a: only
  the recovery tests changed; recorded. Checkpoint `c7-done`

## Done when

SC-001 to SC-004 hold. The size allowlist only shrank. The layer allowlist is still empty. Lint and pyright are
no worse than the baseline.
