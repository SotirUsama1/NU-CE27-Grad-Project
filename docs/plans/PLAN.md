# Plan: LLM architecture on Peter's 3-robot fleet

What is open, what is done, and what the Gazebo scenario runs showed. Every code change itself is in
`CHANGES.md` (with `changes.patch` to re-apply it on Peter's next branch).

Fleet: husky1 (Husky + UR10e), mir1 (MiR-250 + UR10e), jackal1 (Jackal + UR3e, the only scout).
Planner and supervisor: qwen2.5:7b-instruct (7.6B, Q4_K_M) on Ollama, temperature 0.

## Decisions

- 2026-12-14: fix every problem that is not caused by the model now; leave the model's own mistakes until the
  model is changed (a larger model is planned).
- The LLM stays the supervisor: it judges RETRY, REPLAN or ESCALATE from the failure ROS reports.
- Peter's files stay identical; robot faults in his code are listed for him in `CHANGES.md`.
- No file over 100 lines grows: a fix that would grow one splits it.

## Gazebo scenario results (`tests/runs/20261213-LH/`, one run each)

| Scenario | Request | LLM plan | Robots |
|---|---|---|---|
| S1 | A-037 to the dock | ✅ | ✅ |
| S2 | same, Arabic and English | ✅ | ✅ |
| S3 | a box we can carry from D1-0 level 2 to the truck | ✅ | ❌ D-003 static (fixed since: static boxes unpickable in Gazebo runs) |
| S4 | C-004 or C-104 to the truck | ✅ (scored partial: C-004 listed as rejected) | ❌ first run "Optimizer fail" carrying 8 kg; ✅ reruns at 2 kg and 8 kg |
| S5 | inspect A-009, then A-037 to the dock | ✅ | ✅ (jackal1 slow to arrive at A-009) |
| S6 | swap A-037 and D-006 | ❌ D-006 sent to `zone_a` | ❌ husky1 no path to D-006's spot; escalated |
| S7 | A-037 and C-004 to the truck | ✅ second try (validator caught C-004) | ✅ |
| S8 | A-037 or D-006, whichever is quicker | ❌ moved both boxes | ✅ |
| S9 | D1-0 level-2 box to the truck after a check, A-037 to the dock, at once | ❌ A-007 instead of A-037; pickups wait for the check | ❌ jackal1 stalled on the way to the truck; escalated |
| S9 rerun 2026-12-14 (`20261214-LH/S9`, `S9b`) | same | ❌ same plan (temperature 0) | ❌ S9: jackal1 3 cm from the dock goal could not turn, 3 stalls, escalated. S9b: the dock check passed on a retry; husky1 picked D-006 (CARRYING); jackal1 drove to A-007, which has no pick place in Gazebo: 3 pick failures, escalated |
| S9c (`20261214-LH/S9c`, after groups 1 and 2) | same | ✅ A-037 and D-006 (first answer cut at 256 tokens, the retry was valid) | ❌ check ✅; mir1 picked A-037, husky1 picked D-006 (one drive stall, retried); mir1's path to the dock stopped 2.9 m short (husky1 beside it) and raised an error: escalated at once (fixed since, #16); husky1 at the dock: 3 floor puts failed in `pick.py` ("no place on the floor", #17): escalated |
| Truck gate (`20261214-LH/S10`) | A-037 to the dock, D-006 to the truck after a check, concurrently | ✅ (also gated A-037 on the check: not asked) | ❌ partial: check ✅, both picks ✅ first try, mir1 delivered D-006 ✅; husky1 never reached the dock (jackal1 parked on it after its check, mir1 unloading beside it): 3 drive failures, escalated after mir1's delivery (#14 worked) |

## Problems caused by the model (left until the model changes)

| Where | Mistake |
|---|---|
| S6 | a swap sends D-006 to `zone_a` instead of `slot:box_a_037` |
| S8 | "or … whichever" moves both boxes instead of one |
| S9 | copies `box_a_007` for A-037 (A-007 is nowhere in the prompt) |
| S9 | makes the pickups wait for the check ("may be collected now") |

Possible safety nets for later: prompt examples for a swap and an "or"; validator rules (box ids must appear in
the prompt; "may be collected now" means no PICK waits for an INSPECT; one box for a choice; slots for a swap).

## Problems not caused by the model (fixing now)

| # | Problem | Seen in | Status |
|---|---|---|---|
| 0 | a drive with no path waited 600 s (×3 supervisor tries) | S6 | ✅ done: fails after 6 "no valid path" answers (~17 s) |
| 1 | the backend's own log was not kept | S6, S9 | ✅ done: `<case>.log` at INFO |
| 2 | mir1 and jackal1 positions not logged | S6, S9 | ✅ done: `poses-<case>.log`, all 3 robots every 3 s |
| 3 | REPLAN is turned into RETRY for step plans; the LLM's 1,600-token patch (~95 s) is thrown away | S5, S8, S9 | done 2026-12-14 (design below); short answers verified (48–71 tokens, ~7 s); a REPLAN not yet chosen in Gazebo |
| 4 | escalated after one stall; the failed task had no robot (`robot None`) | S9 (S6 after RETRY) | explained 2026-12-14: 3 failures of one task use the budget (2), the third escalates without the LLM, by design |
| 5 | jackal1 "Failed to make progress" when almost there and a large turn in place is left | S5, S9, S9b | `nav-<case>.log` (S9b): at the dock the turn command reached the wheels (wz 0.5–0.9) and the robot did not turn; at A-007, 0.27 m off with 2.2 rad left, the controller sent 0. Cause found 2026-12-14: Jackal's wheels in Gazebo barely turn it in place below wz ~0.8 (0.5 → 0, 0.8 → 0.22 rad/s, 1.5 → 0.84), though they turn it fine while driving. ✅ fixed in our Nav2 launch: `turn_boost` (jackal only) lifts an in-place turn command to 0.8 rad/s; plain Nav2 goals at the dock and at A-007 now finish their turn in 7–12 s. Still seen on one long drive (not fixed, notes): ~50 s pushing at 0.5 m/s without moving near (-3.5, 2.0), next to the other robots' spawns; and a stop 0.31 m from the A-007 goal (tolerance 0.25) with near-zero commands. A-007 can no longer be planned (#10) |
| 6 | husky1 found no path to D-006's spot (stale obstacle or too tight) | S6 | to diagnose |
| 7 | mir1's unstick "still inside the keep-out zone" | S6 | to diagnose |
| 8 | a robot with no goal creeps: jackal1 2.6 m (S6); mir1 ~1 m and 3 rad (S9, S9b) | S6, S9, S9b | `nav-<case>.log`: Nav2 sent mir1 no command at all, so it is not the backend or Nav2; physics or another command source. Checked 2026-12-14: no message reaches `/mir1/mir_velocity_controller/cmd_vel_unstamped`, yet its left wheel turns at ~-0.085 rad/s and the right at ~-0.003, so mir1 creeps ~1 cm/s and turns ~0.016 rad/s. Cause is in Peter's MiR model (wheels / friction); finding written for Peter in `CHANGES.md`, his files untouched |
| 9 | the unstick reports RECOVERED with `moved_m: 0` (only cleared costmaps): the LLM reads "unstick worked" and retries | S9, S9b | ✅ done 2026-12-14 (group 1) |
| 10 | catalog says A-007 movable, Gazebo has no `shelf_box_a_007` pick place: the validator allows a box the robot cannot reach | S9b | ✅ done 2026-12-14 (group 1) |
| 11 | a pick failure "no place called ..." is retried (it can never pass) | S9b | ✅ done 2026-12-14 (group 1) |
| 12 | a plan may use a box the prompt never showed (`box_a_007` for A-037: a copy slip, the model's own ids say a037); the validator only checks that the box exists | S9, S9b | ✅ done 2026-12-14 (group 1) |
| 13 | idle robots take work in name order (husky1, jackal1, mir1): the only scout took a carry while mir1, a carrier nearer the box, stood idle | S9b | ✅ done 2026-12-14 (group 2 below) |
| 14 | an ESCALATE ends the whole mission: husky1 held D-006 and stopped | S9b | ✅ done 2026-12-14 (group 2 below) |

| 15 | a robot that has finished stays where it stopped: jackal1 stood 0.7 m from the dock point after its check, mir1 stayed after unloading; the dock point was inside their costmap outlines, so husky1 had no path (3 failures). `traffic_guard`'s AWAY did not help: husky1 was 3.5 m away, and mir1 (stopped by jackal1) has a lower name priority | S10, S9c | design below (group 3) |
| 16 | a Nav2 path ending short of the goal raised an error (status 0): ESCALATE at once, no unstick, no retry | S9c | ✅ done 2026-12-14: counts as "no valid path yet" (`path_reservations.reaching`) |
| 17 | husky1's floor put of D-006 at the dock failed 3 times ("no place on the floor next to the robot", 27 s of search each); the box did not slip in the gripper; the same put worked in S8. `pick.py` checks only robot-relative geometry and does not say why each spot was rejected | S9c | Peter's file: finding for Peter (`CHANGES.md`) |
| 18 | near the dock husky1's controller sent only ~0.1 rad/s (wrong way), too weak to turn a Husky: a stall, fine on the retry | S9c | watch; if it repeats, `turn_boost` for the Husky too |
| 19 | the supervisor sees only "Navigation failed (status=6)", not what is around the robot, so it answers RETRY blindly | S9c, S10 | design below (group 3) |

Correction: jackal1 "creeping" in S9c was `traffic_guard`'s AWAY moving it out of husky1's way (on the keyboard topic,
which `nav-<case>.log` does not record), not a physics fault.

Not ours to fix here: Peter's robot faults (`CHANGES.md`), the one-off Nav2 crash at a fleet start (S5), the
8 kg holding note (recheck later), the S4 partial scoring (left as is).

## Design: a real REPLAN (#3)

**Today.** For a DAG mission the supervisor LLM writes RETRY / REPLAN / PATCH_DAG / ESCALATE and a patch. A
REPLAN is turned into a RETRY (`replan.py`) and its patch is thrown away. In S5 and S9 the LLM wrote ~1,600 tokens
of patch per REPLAN (~95 s each) for nothing.

**New flow.** The LLM stays the supervisor and still judges from the ROS failure (`reason`, `values.recovery`).
1. Supervisor prompt (`PATCH_INSTRUCTIONS`): RETRY, REPLAN and ESCALATE answer with `patch: null` (short answer).
   PATCH_DAG with a patch stays as it is (contingency fallback, robot retirement).
2. On REPLAN for a compact-planned mission (step keys `*_go/_load/_unload/_check`), `triage_dag` calls the new
   `replan_compact.py`. It asks the **compact planner** (same prompt, live state and box facts as the first plan)
   for the work still to do, with a replan note:
   - done work (boxes placed, inspections done), boxes this mission's robots hold now;
   - work in progress on another robot (left out);
   - the failure: robot, step, reason, unstick result;
   - "plan only the work still to do; a held box: PLACE it, no PICK; don't repeat done work".
3. The answer is read like a first plan (`CompactPlan`, `compact_errors`, expansion), with these differences:
   - a held box may be PLACEd without a PICK, and its PLACE waits for its completed load;
   - a PICK of a delivered box, or any step on work in progress, is an error;
   - new step keys get a prefix `r<n>_` so they are new to the mission.
4. The result becomes a patch: cancel every PENDING step of the replanned work, add the new steps. It goes through
   `validate_patch` as any PATCH_DAG (DAG rules, cargo kept with its robot, same destinations).
5. Errors go back to the planner once (its normal retry message). Still invalid → RETRY, with the reason logged.
   A valid replan is applied as a PATCH_DAG whose reason starts with "REPLAN:".

**Limits.** A replan can change the order, waits, inspections and which robot takes a box not yet loaded. It can
not change a box's destination (`validate_patch` keeps it, by design). Non-compact missions keep REPLAN = RETRY.

**Tests.** New `test_replan_compact.py` with a fake LLM: held box placed without PICK; delivered box re-picked is
refused; invalid twice → RETRY; valid → PATCH_DAG applied. Existing PATCH_DAG tests must still pass.

## Design: group 1, backend guards (#9, #10, #11, #12), done 2026-12-14 (497 passed, 1 known failure)

1. **Boxes the prompt showed (#12).** A compact plan may name only boxes the prompt showed: the box facts and the
   boxes in the places list. Any other box is an error that goes back to the planner with the nearest shown id
   ("box_a_007 was not shown; did you mean box_a_037?"). Also on a REPLAN. Requests that name no box are covered:
   the facts list the boxes on the racks they name.
2. **No pick place (#10).** In Gazebo runs (`FIXED_BOXES_UNPICKABLE`), a box on a shelf whose catalog `approach`
   is null (Gazebo has no `shelf_box_*` place in front of it) is unpickable for every robot, like a static box:
   the facts say why, and a plan loading it is rejected.
3. **Permanent failures (#11).** A failure whose reason says the place does not exist ("no place called") is
   marked `values.permanent`. The supervisor prompt says such a step can never pass. If the LLM still answers
   RETRY, the backend treats it as REPLAN; if no valid replan comes, ESCALATE (never RETRY).
4. **What the unstick did (#9).** `values.recovery` carries `moved_m` and `escaped`, and `success` is true only
   if the robot got out (escaped) or moved at least 5 cm. A costmap clear alone says so in `detail`: "only the
   costmaps were cleared; the robot did not move". The LLM still decides; a retry after a clear can work (S9b).

Tests: one per rule. Then the full suite and ruff.

## Design: group 2, dispatch and escalation (#13, #14), done 2026-12-14

**Who takes a task (#13).** Today each pass walks the idle robots by name and each takes the first task it can.
New: when a task starts a new affinity group (its box or inspection has no robot yet), it goes to the eligible
idle robot with the lowest cost:
- cost = route length on the topo graph from the robot's node to the task's target;
- a robot that is the fleet's only scout gets a penalty (e.g. +50 m) for a carry task, so it stays free for
  inspections while a carrier is idle;
- a robot not chosen simply does not claim it this pass (it may claim other work).
Steps of a group that already has a robot keep that robot (affinity), as today.

**What an ESCALATE stops (#14).** Today the mission becomes ESCALATED and no task of it can be claimed. New: the
failed robot is held for a human (as today) and its affinity group stops (its PENDING steps are canceled, and
the steps that depend on them). The other groups go on; the mission ends ESCALATED when they are done (the
report shows what finished). A robot holding a box keeps it: a human takes over.

Decided: scout penalty +50 m; a step that waits on a canceled step is canceled too. Code: `tasks/assignment.py`
(`Chooser.better_robot`: a robot passes a task over at most `PASS_OVER_S` = 15 s, then takes it anyway; route
cost from the robot's `current_node`), `models/failure_scope.py` (`stopped_task_ids`, `close_after_failure`),
`task_failures.py`, `mission_completion.py` (a FAILED step marked `escalated` makes the mission end ESCALATED once
nothing else is left). Tests: `test_dispatch_scope.py`, `test_dispatch_scope_db.py`.

## Plan: everything found since S9 (2026-12-14, user: do it all, then S9 and S10)

| Step | What | Problem |
|---|---|---|
| 1 | group 1 backend guards ✅ | #9, #10, #11, #12 |
| 2 | ~~Gazebo runs register each robot at its own home node~~ dropped: the topo graph has no `home_<robot>` nodes; costs use each robot's `current_node`, updated on every arrival | #13 |
| 3 | dispatch: a task that starts a new affinity group goes to the eligible idle robot with the shortest route; the only scout pays +50 m for a carry; a robot passes a task over at most 15 s (then takes it anyway) ✅ | #13 |
| 4 | escalation: a DAG failure stops only its affinity group and the steps that wait on it; the rest goes on; the mission ends ESCALATED when it is done (at once if nothing else is left). Rule-path missions as before ✅ | #14 |
| 5 | diagnose jackal1's turn in place near a goal (Gazebo, one robot, no scenario); fix in our Nav2 config if the cause is there ✅ | #5 |
| 6 | diagnose mir1 creeping with no command; Peter's MiR files stay identical, a finding goes to `CHANGES.md` for Peter ✅ | #8 |
| 7 | full suite, ruff, `CHANGES.md`, `changes.patch`; then Gazebo S9, then S10, with all logs | |


## Design: group 3, a robot that has finished leaves, and the supervisor sees what is around (#15, #19)

Agreed with the user 2026-12-14. Nothing here names the dock or the conveyor: the map says where robots wait.

1. **Wait spots in the map.** Topo graph nodes of type `wait`; `robot` set: only that robot's (`wait_husky1`,
   `wait_mir1`, `wait_jackal1` at the robots' real start poses), no `robot`: shared. Not landmarks, so the planner never sees
   them. A map adds its own.
2. **Parking (`tasks/parking.py`).** An IDLE robot (live pose) more than 0.6 m from every wait spot leaves after
   10 s idle (at once when another robot waits for its spot, or a CLEAR_WAY names it), unless its own next step
   goes to where it stands. With work still queued for it (PENDING steps of a group it holds): the nearest free
   wait spot it may use; else its own. The drive goes through the same reservations as a task and is canceled
   when the robot claims a task.
3. **A held spot is waited for.** A drive whose goal has another robot within 1.0 m waits for it to leave
   (not a failure), up to 120 s; then it fails as a normal drive failure with the reason.
4. **What the robot sees (`values.seen`).** Every drive failure carries: where the robot is, its goal and how
   far, and each robot within 4 m of it or of its goal: position, status, what it is doing, the box it holds,
   distance to the goal, and its `traffic_guard` state. The prompt explains it.
5. **New supervisor answers.** `CLEAR_WAY {robot}`: an IDLE robot listed in `values.seen` near the goal or the
   robot moves to a wait spot, then the step is retried. `WAIT {seconds}` (5–120): the step is retried after
   that time. Both are checked like a patch (wrong robot, busy robot, bad time: back to the LLM once) and count as
   attempts like RETRY.
6. Later: the lidar node for unknown obstacles (size and place), task priorities.

## Models on Amazon Bedrock (2026-12-14)

Tested on the account (us-east-1, IAM keys): usable: Claude Opus 4.6, Sonnet 4.6, Opus 4.5, Sonnet 4.5, Haiku 4.5
(through `global.` / `us.` profiles), gpt-oss-120b / 20b, Qwen3 Next 80B, DeepSeek V3.2, Amazon Nova. Blocked
("not available for this account"): Claude Opus 4.7, 4.8 and every 5.x; OpenAI GPT-5.x / 6.x (an admin request).
The account is shared (other users' Opus 4.6 calls in CloudWatch). Cost estimate from the 20 Gazebo runs so far
(10,800 input / 590 output tokens a run on average): about $0.05 a run with Sonnet 4.6, $0.12 for the heaviest.
Next: S10 with `LLM=bedrock`, then compare the plans and the cost with qwen2.5:7b.
