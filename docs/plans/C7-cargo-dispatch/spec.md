# Feature Specification: C7 — Cargo-aware dispatch (one box per robot, impossible swaps, stuck drives)

**Feature dir**: `docs/plans/C7-cargo-dispatch/` · **Created**: 2026-12-11 · **Starting state**: `final_state`
with the C6 night-run work uncommitted (checkpoint `refs/c6-night/09-gazebo-l`) · **Rules**: C6
`constitution.md` (MVC layers, 100-line files, the size allowlist only shrinks, baseline compare after each step)

## Why

The first Gazebo runs with real PICK / PLACE (C6 T023, `docs/plans/C6-planning-v2/runs/gazebo-l.md`) showed
three dispatch problems that sim_mock cannot show, because carrying is not physical there.

1. **A robot holding a box was sent to pick another one.** L_S6_1 (A-037 and D-006 swap places), M0+ plan
   right, husky1 in maintenance, so husky2 was the only robot that can carry either box. husky2 drove to A-037,
   then 21 m to D-006 without picking anything, back to A-037 and picked it (CARRYING), then to D-006 to pick it
   while still holding A-037. The arm holds one box: the pick failed and the mission escalated.
2. **A swap with one working carrier cannot be done, and nothing says so before the robots move.** Even with
   problem 1 fixed, husky2 cannot put A-037 on D-006's spot while D-006 is there, nor pick D-006 while holding
   A-037. The plan passed the validator.
3. **A stuck drive is retried from the same place with nothing changed.** L_EASY_SEQUENTIAL, M0+ plan right:
   jackal1 "Failed to make progress" near (-0.9, 1.3) on its way to A-009; each supervisory RETRY sent the same
   path again from the same spot, three times, then ESCALATE. The same robot passed the same place minutes later
   in the next run. `go_to.py` (the Sim's navigator) unsticks a robot between tries; the backend does not.

## Current behaviour (checked in the code, 2026-12-11)

- `models/TaskModel.py` (claim): a robot takes the oldest ready task it is eligible for. The affinity-group check
  only stops **another** robot from taking a group's task once one robot has claimed the group; it does not stop
  the **same** robot from starting a second cargo group before finishing the first.
- Nothing in the backend knows that a robot holds a box during dispatch. C6 US9 keeps "the box a robot holds"
  (completed load, unload not yet completed) for the planner's live state only.
- `stores/agents/validator.py` checks that a robot can start each affinity group, not that the groups can be
  done with the carriers in service at the same time.
- A NAVIGATE_TO that Nav2 aborts goes to the supervisory layer; RETRY re-sends the same goal (`RosBridgeStore`).

## User stories

### US1 — One box per robot, and a robot finishes its box first (P1)

- AC1: A robot that has claimed a task of a cargo group (a box's affinity group) claims no task of another cargo
  group until the first group's last task (the unload) is completed, or the group is canceled or handed to
  another robot by the supervisory layer.
- AC2: Groups that carry nothing (the scout's INSPECT group) are not blocked by AC1.
- AC3: In sim_mock, L_S6_1's plan with one carrier in service runs one box's tasks in order (go, load, go,
  unload) before the other box's go. A test fixes this order.
  *Note (plan D4, T006):* for the swap itself the robot cannot finish the first box (its put-down waits for the
  other box to be picked), so with one carrier it picks A-037 and stops instead of picking D-006 too; US2 rejects
  that plan before it runs. `test_cargo_claim.py` fixes the order for independent boxes, `test_cargo_claim_swap.py`
  the swap.
- AC4: Cases with more than one carrier keep their behaviour: the baseline benchmark (m0, control-parallel,
  control-sequential) and the C6 dev cases give the same results as before.

### US2 — A swap that needs two carriers is rejected before any robot moves (P1)

- AC1: The validator rejects a plan whose boxes would have to be held at the same time by one robot: an exchange
  (box X goes to box Y's spot and Y to X's spot, with no free spot used in between) when the robots in service
  that can carry both boxes are fewer than two. The reason names the boxes and the robot, e.g. "swapping A-037
  and D-006 needs two robots that can carry them, or a free spot in between; only husky2 can now".
- AC2: The mission ends REJECTED with that reason; the planner's retry sees it as a validator error (the prompt
  is not changed: it is frozen until the user's held-out set is run).
- AC3: With two carriers in service the same exchange is accepted and runs (sim_mock S6 cases unchanged).
- AC4: A "robot in service" is one not in MAINTENANCE or quarantine, the same notion the dispatcher uses.

### US3 — A stuck drive gets a recovery move before it is retried (P2)

- AC1: When Nav2 aborts a NAVIGATE_TO because the robot made no progress, the backend runs a recovery on that
  robot before the next try: clear its costmaps and move it out of the stuck spot (as `go_to.py` does).
- AC2: The number of tries and the recovery are settings; the supervisory layer still decides RETRY or
  ESCALATE, and sees in the failure context that a recovery ran and what it did.
- AC3: Testable without Gazebo: a sim_mock fault "stalled once" makes the first drive fail; the run shows the
  recovery, then the retry succeeding.
- AC4: In Gazebo, L_EASY_SEQUENTIAL is run 3 times per planner; a stall, if it happens, is recovered or ends in
  ESCALATE with the recovery in its context.

## Success criteria

- SC-001: L_S6_1 in Gazebo with husky1 in maintenance ends REJECTED with the US2 reason, for both planners, and no
  robot moves.
- SC-002: The US1 order test passes, and the baseline compare shows no change except the new tests.
- SC-003: L_S1_1 and L_EASY_SEQUENTIAL still complete in Gazebo (US3 AC4).
- SC-004: No file over 100 lines is added; `dispatcher.py`, `TaskModel.py` and `RosBridgeStore.py` do not grow
  (the size allowlist only shrinks): new logic goes into new small modules.

## Out of scope

A temporary spot for a swap with one carrier (option b; later, if needed); choosing the nearest robot; the husky1
carry failure (paused investigation, separate); prompt changes; the backend driving the last metres to a shelf
(`pick_bridge.py` keeps its `go_to.py` approach).

## Open questions

- O1: US3's recovery: call the Sim's own unstick (`go_to.py` / navigator) through the bridge, or Nav2's behaviour
  servers (clear costmaps, back up) from the backend. Decided in plan.md after reading both.
- O2: US1 AC1 when a pick fails and the supervisory layer retries it on the same robot: the robot is still
  "in" that group, so it keeps it. To confirm in plan.md against `dag_recovery`.
