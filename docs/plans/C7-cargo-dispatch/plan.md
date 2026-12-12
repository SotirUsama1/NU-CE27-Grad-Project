# Implementation Plan: C7 — Cargo-aware dispatch

**Spec**: `spec.md` (same folder) · **Written**: 2026-12-11 · **Rules**: C6 `constitution.md` (MVC layers,
100-line files, the size allowlist only shrinks, `bash tests/run_baseline.sh compare` after each step, a new test
file means `record`) · No commits unless the user asks; checkpoints only (`refs/c6-night/NAME`).

## Decisions

- **D1 — US1 counts a "segment", not a whole group.** A cargo group (a box's affinity group, `cargo_<box>`) can
  pick and place its box more than once (to a free spot, then on). The robot is tied to the group only while the
  current trip is open: from the first task it takes after the previous put-down, up to the next
  WAIT_FOR_UNLOAD. If it were tied to the whole group, a plan that parks box X on a free spot, moves Y and then
  takes X on would block itself with one carrier.
- **D2 — "Busy with a cargo group" in SQL.** Robot R is busy with group G when:
  - the mission of G is still open (not COMPLETED, REJECTED, CANCELING, CANCELED or ESCALATED);
  - G has a WAIT_FOR_LOAD or WAIT_FOR_UNLOAD task (that makes it a cargo group);
  - the latest task of G that R has CLAIMED or COMPLETED, by `sequence_order`, is not a completed
    WAIT_FOR_UNLOAD;
  - G still has a WAIT_FOR_UNLOAD after that task that is not COMPLETED or CANCELED.

  A candidate task is then refused when R is busy with a group G and the candidate belongs to another cargo
  group. Tasks of the same group, inspection groups (no cargo, US1 AC2) and legacy tasks (no `step_key`) are
  not affected. T001 first checks that `sequence_order` follows each group's chain, which the validator already
  forces to be strictly ordered; if it does not, the clause uses `depends_on` instead.
- **D3 — O2 answered.** A supervisory RETRY puts the failed task back to PENDING with no robot
  (`models/task_failures.py: resolve_task_failure`). The group's earlier completed tasks keep their robot. So:
  - the robot is still busy with that group (D2);
  - other robots are still kept out by the existing affinity check;
  - the same robot takes the retried task again.

  When the failed task was the group's first task, the robot holds nothing and is free, which is correct. No
  change is needed for O2. A test fixes this case.
- **D4 — US2 checks "held while waiting" in general; an exchange is its main case.** The spec's rule is about
  boxes that one robot would have to hold at the same time. With D2 that is not only a swap. Take "pick X, place
  X on Y's spot after Y is picked": `after` on a PLACE delays only the loaded trip (`compact/expand.py`), so X's
  robot can pick X and then wait, holding it, for Y to go. With one carrier that robot can never start Y (D2):
  the mission would hang. Without US1 it would try to pick Y while holding X, which is today's S6 failure. The
  check works on the primitive DAG:
  - **Segment**: one trip of a cargo group, the tasks up to and including one WAIT_FOR_UNLOAD.
  - **S1 waits on S2 while holding** when:
    - S1 and S2 are in different groups;
    - a task of S2 is an ancestor of S1's unload (through `depends_on` or the group chain);
    - S2's unload is not an ancestor of S1's first task.
  - **The rule**: for each segment S, S and every segment reachable from it through such waits can be held at
    the same time. They need that many different robots in service, each one able to run its segment (a
    matching, done with Kuhn's algorithm; there are only a few segments). If no such matching exists, the
    validator adds an error.
  - **The reason text**:
    - For a cycle (an exchange): "swapping A-037 and D-006 needs two robots that can carry them, or a free spot
      in between; only husky2 can now".
    - For a plain wait: "the robot that picks A-037 would hold it while waiting for D-006 to be moved; only
      husky2 can carry them now: make A-037's pick wait until D-006 is put down".

  Both reasons are validator errors, so the planner's retry sees them (US2 AC2), and the prompt is not changed.
- **D4a — Changed during T009:** a wait S1 → S2 counts only when S1 can start before S2 in the validator's order
  (the dispatcher starts trips in that order), or when S1 and S2 wait on each other (a cycle). Without this, a
  swap through a free spot would need two robots, which is wrong: the robot takes the first trip, then the second.
  The check runs only when the plan has no other validator error.
- **D5 — "In service"** is the validator's existing `active` set (status IDLE or BUSY), so MAINTENANCE and
  quarantined robots are out (US2 AC4). Eligibility is the validator's own `eligible[step_key]`.
- **D6 — O1: recovery through the Sim's own unstick, sent over the pick bridge.**
  - **Why not Nav2 from the backend:**
    - Nav2's `backup` behaviour is blind to the map.
    - It refuses to start when the robot already touches something, which is the case near a rack
      (`navigator.py: escape_to_free_space` says so).
    - It would mean new action code in `RosBridgeStore` (1033 lines).
  - **What we use instead:** `navigator.py` already has a tested escape. It drives to the nearest free cell
    outside the planner's keep-out zone, checking the lidar.
  - **The new Sim parts:**
    - `scripts/unstick.py` (under 100 lines):
      - builds a Navigator for the robot and waits until it is ready;
      - clears the local and global costmaps (Nav2 `clear_entirely_*` services);
      - runs `escape_to_free_space()` when the robot is inside the keep-out zone;
      - prints one JSON line: `success`, `moved_m`, `escaped`, `cleared`.
    - `pick_bridge.py` gets a mode `unstick` that runs it. No box and no approach move are needed.
  - **The backend side:** it reuses `PickStore.run(robot, box="", mode="unstick")`. The transport is the same,
    so there is no new socket.
- **D7 — When a recovery runs.**
  - Nav2 Humble's FollowPath and NavigateToPose results carry no error code. "Failed to make progress" appears
    only in the controller's log.
  - So the recovery runs after any NAVIGATE_TO that ends ABORTED, except:
    - a timeout;
    - an invalidated reserved path;
    - a blocked corridor (no goal was sent);
    - a canceled execution.
  - It runs before the failure is recorded, so the supervisory layer sees the result in
    `failure["values"]["recovery"]` (`ran`, `success`, `status`, `detail`, `seconds`) and in its triage context
    (US3 AC2). It has to sit inside `values`: the worker copies a fixed list of fields
    (`failure_event._FAILURE_FIELDS`), and a top-level key would be dropped.
  - It needs a recovery transport: the `picker`, which is set when `ROBOT_CARGO` is on. Without one the
    recovery is skipped and the context says `ran: false`.
- **D7a — Changed during T022 (Gazebo):** the recovery runs after any failed NAVIGATE_TO except a canceled one,
  timeouts and invalidated paths included. In seq-1 (M0+) husky2, carrying A-037 to the dock, stopped near a rack
  at about (-7.8, 7.2); the planner found no path from there, the backend invalidated the reserved path, and the
  RETRY planned in vain every 5 s until its deadline (ESCALATE). Both failures were excluded by D7, so no recovery
  ran, yet that is exactly the keep-out case the unstick handles.
- **D8 — Settings** (`helpers/config.py`): `NAV_STALL_RECOVERY: bool = True`, `NAV_STALL_RECOVERY_TIMEOUT_S:
  float = 90.0`. The number of tries stays `SUPERVISOR_MAX_RETRIES` (2): RETRY or ESCALATE is still the
  supervisory layer's decision.
- **D9 — The sim_mock fault "stalled once"** (`benchmarks/faults.py`): a new kind, `nav2_stall_once`. The first
  NAVIGATE_TO to the fault's node returns ABORTED in sim_mock too; today's `nav2_abort` is Gazebo only. A fake
  recoverer in the benchmark records the call and returns success, and the retry then succeeds (US3 AC3).

## Where the code goes (no listed file grows)

| Change | New module | Shrinks first (refactor on touch, then compare) |
|---|---|---|
| US1 claim clause (D2) | `models/claim_sql.py`: the claim query text and `CARGO_BUSY_SQL` | `models/TaskModel.py`: the SQL leaves it (about −45 lines) |
| US2 check (D4) | `stores/agents/cargo_holding.py`: segments, waits, matching, reasons | `stores/agents/validator.py`: `robot_meets_requirements`, `_number` and `_shelf_ok` move to `stores/agents/robot_match.py` (about −50 lines); the six importers are updated |
| US3 hook (D7) | `tasks/drive_failure.py`: `failure_from_result()` and `recover_stalled_drive()` | `tasks/dispatcher.py`: the failure dict built in `_execute_claimed_task` moves out; one call stays |
| US3 Sim (D6) | `Sim/.../scripts/unstick.py` | `pick_bridge.py`: a few lines for the new mode (Sim files are outside the backend allowlist) |
| US3 fault (D9) | none (`benchmarks/faults.py` is 72 lines; if it passes 100, `benchmarks/fault_kinds.py`) | none |

The layer rules hold:
- models import only models and helpers;
- `stores/agents` imports models through the db object, as today;
- `tasks/drive_failure.py` sits beside `tasks/cargo.py`, which already does the same thing for picks.

## Tests

- **US1** (`regression_tests/test_cargo_claim.py`, against the test database, like `test_dag_queue.py`):
  1. one carrier, two cargo groups: after the first group's NAV, the robot is refused the second group until
     its unload is completed;
  2. two carriers: the second robot takes the second group at once (AC4);
  3. an inspection group is never blocked (AC2);
  4. a RETRY of a task in the middle of a group: the same robot takes it back, and the other group stays
     blocked (D3);
  5. a group that parks its box and picks it again lets the robot do another group in between (D1);
  6. a canceled mission frees the robot.

  Plus a sim_mock order test for L_S6_1's plan with one carrier, which fixes the order go, load, go, unload
  before the other box's go (AC3).
- **US2** (`regression_tests/test_cargo_holding.py`, pure functions):
  1. a swap with one carrier is rejected with the reason (AC1);
  2. a swap with two carriers passes (AC3);
  3. a swap through a free spot passes with one carrier;
  4. a plain wait without the pick ordered is rejected, and with it ordered it passes;
  5. a 3-cycle with two carriers is rejected;
  6. MAINTENANCE counts as out (AC4).

  A benchmark expectation for L_S6_1 with husky1 out: REJECTED, for both planners (SC-001 in sim_mock first).
- **US3**:
  - `regression_tests/test_drive_recovery.py`: the failure dict holds `recovery`; no recovery after a timeout,
    an invalid path or a cancel; the setting switches it off.
  - A sim_mock benchmark case with `nav2_stall_once`: the recovery is recorded, then RETRY, then COMPLETED
    (AC3).
- **After each step:** `bash tests/run_baseline.sh compare`. A new test file means `record`, with the reason
  written down. A changed verdict in the m0, control and C6 dev cases is a stop: it is explained to the user
  before going on (US1 AC4, US2 AC3).
- **Gazebo, at the end** (`tests/run_gazebo_l.sh`, husky1 parked in MAINTENANCE as now):
  - L_S6_1 for both planners: REJECTED, no robot moves (SC-001);
  - L_S1_1 once per planner (SC-003);
  - L_EASY_SEQUENTIAL three times per planner (US3 AC4).

  Results go in `runs/gazebo.md` with the fleet logs.

## Risks

- **R1 — D4 is stricter than the old validator.** A plan that used to pass because two carriers happened to be
  free can now be rejected when only one is in service. That is the point, but the baseline compare may show
  it. Each changed verdict is checked by hand.
- **R2 — Wrong pick among carriers.** With carriers of different abilities, the greedy claim can still give
  segment S1 to the only robot that S2 needs. The mission then waits until the supervisory layer or a cancel
  ends it. A dispatcher that thinks ahead is out of scope (the spec says "nearest robot" too); this case gets a
  log warning and is written down.
- **R3 — Moving with a box.** The unstick drives the robot while it may hold a box. `escape_to_free_space`
  moves at 0.15 m/s and checks the lidar; husky1's carry issue is separate and paused.
- **R4 — Different abort reasons.** A Nav2 abort that is not a stall (for example "no valid path") also gets a
  recovery (D7). The recovery only clears costmaps and leaves the keep-out zone, so it is harmless, but it
  costs up to `NAV_STALL_RECOVERY_TIMEOUT_S`.
