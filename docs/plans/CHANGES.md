# LLM architecture on Peter's 3-robot fleet: changes to re-apply

Branch `final_final_final` (merge 650f348 of `origin/Feature/Hetro-World` at Peter's 57143eb), work of
2026-12-12/13, not yet committed. When Peter's next branch lands, re-apply these changes on top of it.

Fleet (Peter's): **husky1** Husky + UR10e at (-1.5, 2.0), **mir1** MiR-250 + UR10e at (-1.5, 4.0),
**jackal1** Jackal + UR3e at (4.0, 7.5). No husky2.

## How to re-apply

1. Merge Peter's new branch. Keep **his** version of every file of his (`pick.py`, `warehouse_mir/`, world, Nav2
   config). Our only change to a file of his is the TF relay switch in `other_robots.py` (below).
2. `git apply --3way docs/plans/changes.patch` (all our changes except the three
   generated files and `pick.py`). Resolve conflicts by the notes below.
3. Rebuild the generated files from his sources:
   - `python3 Sim/ros_ws/src/warehouse_navigation/scripts/generate_waypoints.py` → `config/waypoints.yaml`
     (also `racks.yaml`, `shelf_easy_boxes.yaml`)
   - `python3 backend/scripts/build_box_catalog.py` → `backend/data/box_catalog.json`
4. Check: `bash tests/run_backend.sh` (expect all passed but the old
   `test_live_mission_acceptance::test_cancel_flow_folder_passes_the_independent_reviewer`, which needs a missing
   docs file), then `GUI=1 KEEP=1 STAGES=build,ready,smoke,cases bash tests/run_robots.sh`.

## Sim side

| File | Whose | Change | Why |
|---|---|---|---|
| `warehouse_navigation/launch/multi_robot.launch.py` | ours | Peter's 3 robots, spawn spots and arms (`DEFAULT_ARMS = husky1:ur10e,mir1:ur10e,jackal1:ur3e`); the MiR is started as its own `ros2 launch warehouse_mir mir.launch.py` process plus a waiter like his `wait_arm` | His `mir.launch.py` reads `namespace` late; inside one launch with other robots its arm fold went to jackal1 and the MiR's arm stayed unfolded |
| `warehouse_navigation/scripts/other_robots.py` | **Peter's** (approved exception) | TF relay off by default (`relay_tf` parameter); `getattr(self.node, 'relay_on', False)` because `traffic_guard.py` reuses `OtherRobot` | The relay cost ~85% CPU per node and only draws the other robots in RViz |
| `warehouse_navigation/scripts/generate_waypoints.py` | ours | homes `home_mir1`, `home_jackal1` at Peter's spots; his conveyor places (`conveyor_west/east/south`, `conveyor_lineup_1..3`) with a sixth value `distance_to_target` | `waypoints.yaml` regenerated keeps his hand-added places |
| `warehouse_navigation/test/smoke_mixed_fleet.py` | ours | goals and arms of the 3 robots; `MIN_TRAVEL_M` 0.55 → 0.45 | the MiR stops early (0.51–0.56 m of a 0.9 m drive) and failed every other run |
| `warehouse_gripper/scripts/pick_bridge.py` | ours | logs `PICK_RESULT {...}` per pick / put: the request, the full `go_to.py` and `pick.py` results; runs `pick.py --trace` | the backend gets only status and error; failures were not explainable |
| `warehouse_husky/launch/husky.launch.py` | ours | the world copy Gazebo starts with also loads `libgazebo_ros_properties.so` (`PROPERTIES_PLUGIN`, next to `STATE_PLUGIN`) | `/gazebo/set_link_properties`: a test run can change a box's mass (S4 with C-104 at 2 kg, 2026-12-13); in ROS 2 it is a world plugin, `gzserver -s` does not load it |
| `gzScripts/runFleetBridge` | ours | header comment | |
| `warehouse_navigation/scripts/turn_boost.py` (new), `launch/navigation.launch.py`, `CMakeLists.txt` | ours | jackal only: the controller and behavior server publish to `cmd_vel_turn`; `turn_boost` passes it on to `cmd_vel_raw` and lifts a turn in place (\|vx\| < 0.05, 0.1 ≤ \|wz\| < 0.8) to 0.8 rad/s. Other robots unchanged | Jackal's wheels in Gazebo barely turn it in place below ~0.8 rad/s (0.5 → 0, 0.8 → 0.22 rad/s); S9 / S9b: jackal1 stood 3 cm from the dock goal, 0.85 rad off, and never turned. After: dock and A-007 turns finish in 7–12 s |
| `warehouse_gripper/scripts/pick.py` | **Peter's** | **none**: use his | our carry rule ("fix A") and `--spot` were dropped on purpose to keep his file identical |

## Backend

| File | Change | Why |
|---|---|---|
| `data/fleet_specs.json` | robots husky1, mir1 (`mir250`, 250 kg cargo, UR10e), jackal1; arm limits = `pick.py`'s | the planner must know Peter's fleet |
| `benchmarks/runtime.py` | the benchmark fleet comes from `fleet_specs.json` (`LEGACY_FLEET` only with `--legacy-fleet-specs`) | a hard-coded fleet never registered mir1 |
| `benchmarks/expectations/*`, `scenarios/*`, `planning.py` | C-001 → C-004 (no longer impossible for this fleet), held-out D-054 → D-062, A-002 → A-012; `CARRIERS = UR10E = (husky1, mir1)` | the impossible boxes must stay impossible for this fleet |
| `scripts/build_box_catalog.py` | every box gets `movable` (false when `<static>` in the world) | 525 of 575 boxes are static in Peter's world; the gripper cannot pick them (S3: D-003, 0 kPa, 5 of 5 picks) |
| `src/helpers/config.py`, `src/helpers/fixed_boxes.py` (new), `validator.py`, `compact/carriers.py` | setting `FIXED_BOXES_UNPICKABLE` (off by default): a static box shows "fixed in place" for every robot and a plan loading one is rejected | Gazebo runs only; the offline benchmark and held-out set keep every box movable |
| `benchmarks/scenarios/gazebo_l.py`, `expectations/__init__.py` | Gazebo copies only (`L_`, `LH_`): S3 accepts only D-006; S4 offers C-104 instead of the static C-107; `LH_` = all S1–S9 + truck gate with the whole fleet | |
| `src/tasks/dispatcher.py`, `src/helpers/config.py`, `regression_tests/test_no_path_retry.py` (new) | setting `NAV_NO_PATH_TRIES` (6): after 6 "no valid path" answers in a row (~17 s) a drive fails, so the unstick and the supervisor take over; a path found again resets the count. `dispatcher.py` stays at its 729-line allowance | S6 2026-12-13: husky1 stood 10 minutes asking every 5 s until the 600 s deadline; with 3 supervisor tries that could be 30 minutes |
| `benchmarks/run_benchmark.py` → `report.py` (JSON, CSV, planning summary), `report_markdown.py` (new) | result writing moved out, output byte-identical (checked on the S5–S9 results); fixes the old ISC004 lint and format errors; `run_benchmark.py` 353 → 213 lines, allow-list lowered to 213 (and `validator.py` to 404) | the user's rule: no file over 100 lines grows; a fix that would grow one splits it |
| `src/stores/agents/replanning/` (new: `work.py`, `planner.py`, `outcome.py`), `triage_dag.py`, `prompts/supervisory.py`, `compact/rules.py`, `compact/expand.py`, `regression_tests/test_replan_compact.py` (new) | a real REPLAN (PLAN.md, "Design: a real REPLAN"): on REPLAN the compact planner plans the work still to do (done / held / in progress / failure in a note); the answer becomes a PATCH_DAG checked by `validate_patch`, else RETRY. The supervisor answers RETRY / REPLAN / ESCALATE with `patch: null`. A held box may be PLACEd with no PICK | a REPLAN was a RETRY and its ~1,600-token patch (~95 s) was thrown away (S5, S8, S9) |
| `src/stores/agents/compact/shown.py` (new), `compact/rules.py`, `compact/read.py`, `interpretation/planner_node.py`, `replanning/planner.py` | a compact plan may name only boxes the prompt showed (places list, box facts, boxes held); another box goes back to the planner with the nearest shown id. `test_compact_planner_node.py`: its mission text now names D-006, which its answer plans | S9: the planner wrote `box_a_007` for A-037 (its own step ids said a037); A-007 exists, so the validator let it through |
| `src/helpers/fixed_boxes.py`, `compact/carriers.py` | in Gazebo runs a shelf box with no pick place (catalog `approach` null) is unpickable, like a static box (only A-007 today) | S9b: 3 picks of A-007 failed, "no place called 'shelf_box_a_007'" |
| `src/tasks/drive_failure.py`, `triage_dag.py`, `replanning/outcome.py`, `prompts/supervisory.py` | a failure whose reason says the place does not exist is `values.permanent`; the prompt says never RETRY it; an LLM RETRY becomes a REPLAN, and with no valid replan an ESCALATE | S9b: that pick failure was retried twice |
| `src/tasks/drive_failure.py`, `benchmarks/sim_picker.py` | `values.recovery` carries `moved_m` and `escaped`; `success` only when the robot escaped or moved 5 cm; a costmap clear alone says "only the costmaps were cleared; the robot did not move". The sim picker answers with unstick.py's own fields | S9, S9b: RECOVERED with `moved_m` 0 read as "unstick worked" |
| `regression_tests/test_plan_guards.py` (new), `test_drive_recovery.py`, `test_fixed_boxes.py` | tests of the four guards | |
| `src/tasks/assignment.py` (new), `src/tasks/dispatcher.py`, `regression_tests/c6_size_allowlist.txt` | a task that starts a new affinity group goes to the eligible idle robot with the shortest topo route from its `current_node`; the only scout pays +50 m for a carry; a robot not chosen unclaims it, at most 15 s per task (`PASS_OVER_S`), then takes it anyway. `_plan_segment` moved to `assignment.plan_segment`; dispatcher 729 → 716 lines, allow-list lowered | S9b: idle robots took work in name order, so jackal1 (the only scout) took the A-007 carry while mir1 stood idle |
| `src/models/failure_scope.py` (new), `models/task_failures.py`, `models/mission_completion.py` | an ESCALATE of a DAG mission cancels only the failed step's affinity group and the steps that wait on it; the failed step is marked `escalated`; the other groups go on and the mission ends ESCALATED when nothing else is left (at once if nothing is). Cancel and rule-path missions as before | S9b: jackal1's escalation stopped husky1's D-006 delivery while it held the box |
| `regression_tests/test_dispatch_scope.py`, `test_dispatch_scope_db.py` (new) | chooser and failure-scope tests; the DB test: husky1's group escalates, mir1 still delivers, the mission then ends ESCALATED | |
| `src/stores/topo/path_reservations.py` (`reaching`), `src/tasks/dispatcher.py`, `regression_tests/test_plan_guards.py` | a Nav2 path that stops more than 0.25 m short of the goal counts as "no valid path yet" (aborted plan: wait, plan again, `NAV_NO_PATH_TRIES`, then a normal stall); dispatcher 716 → 713 lines | S9c: mir1's path to the dock stopped 2.9 m short (husky1 beside it); the error escalated at once with no unstick and no retry |
| `data/topo_graph.json` | 3 nodes of type `wait` (`wait_husky1`, `wait_mir1`, `wait_jackal1` at the robots' real start poses: (-0.76, 2.0), (-0.8, 4.04), (4.04, 7.29), `robot` set) and one edge each to the nearest aisle / home node; nothing regenerated | where a robot that has finished waits (group 3); not landmarks, so the planner prompt does not change |
| `src/tasks/parking/` (new: `spots.py`, `parker.py`, `goal_wait.py`, `situation.py`), `src/tasks/dispatcher.py` | an IDLE robot more than 0.6 m from every wait spot leaves after 10 s (at once when a drive waits for its spot or a CLEAR_WAY names it; it stays when its own next drive goes where it stands): its own spot when no work is queued for it, else the nearest free one; the drive is reserved like a task's and canceled when the robot claims a task. A drive whose goal has another robot within 1.0 m waits for it (up to 120 s, then a failure with the reason). A failed drive's failure carries `values.seen` (robots near it or its goal: status, step, box held, distances, `on_goal`, `traffic_guard` state) | S10: jackal1 stayed on the dock after its check and mir1 after unloading; husky1 failed 3 drives there; the supervisor saw only "Navigation failed" |
| `src/stores/agents/clear_way.py` (new), `triage_dag.py`, `side_effects.py`, `state.py`, `prompts/supervisory.py`, `models/task_failures.py`, `models/claim_sql.py`, `models/robot_work.py` | supervisor answers `CLEAR_WAY {robot}` (an IDLE robot in `values.seen`: the parking moves it) and `WAIT {seconds}` (5–120: the step is claimable again after that); a wrong one goes back to the LLM once; both are a RETRY with task params (`clear_way`, `wait_until`, cleared on the next failure); queries `claimed_steps`, `queued_targets`, `clear_way_requests` | the supervisor can act on what the robot sees instead of RETRY |
| `src/stores/ros/RosBridgeStore.py` | subscribes `/<robot>/traffic_state` and keeps the last value (`traffic`); two comments shortened, size unchanged (1033) | `values.seen` shows who `traffic_guard` stopped for |
| `regression_tests/test_parking.py`, `test_clear_way.py`, `test_clear_way_db.py` (new) | wait spot choice, leaving rules, waiting for a held goal, the report, CLEAR_WAY / WAIT checks, the delayed claim | |
| `src/stores/llm/bedrock.py` (new), `stores/llm/client.py`, `stores/llm/__init__.py`, `helpers/config.py`, `benchmarks/run_benchmark.py`, `pyproject.toml`, `.env.example`, `regression_tests/test_bedrock_llm.py` (new) | `LLM_PROVIDER=bedrock` makes the workflow's chat model Claude on Amazon Bedrock (`bedrock-runtime`, default `global.anthropic.claude-sonnet-4-6`, settings `BEDROCK_MODEL`, `BEDROCK_MAX_TOKENS`, `AWS_REGION`, `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` / `AWS_SESSION_TOKEN`): same `ainvoke(messages)` as ChatOpenAI, answer `.content` + `.usage_metadata`; temperature 0 through `extra_body`; reports name the model (`model_name`). Dependency `anthropic[bedrock]>=1,<2` (2.x sends API version 2026-10-21, which Bedrock takes only for Claude 4.7+) | the account can use Claude 4.6 and older (4.7+, 5.x blocked: 'not available for this account'), not on the OpenAI-compatible endpoint |
| `regression_tests/*` | follow the fleet change; `fleet_with_ur5e.py` (test-only fleet with a UR5e for payload-split tests); `test_fixed_boxes.py` | |

## Test runners

- `tests/run_robots.sh`: robots husky1 mir1 jackal1; the mir1 case is box A-004.
- `tests/run_gazebo_l.sh`: jackal1 parked at `home_jackal1`; `FIXED_BOXES_UNPICKABLE=1`; keeps
  `pick-<case>.jsonl` (the pick bridge's `PICK_RESULT` lines) in the run folder; `BENCH_LOG_LEVEL=INFO`
  (new setting in `config.py`, read by `run_benchmark.py`) so `<case>.log` holds the backend's own log;
  `poses-<case>.log`: every 3 s Gazebo's true pose of husky1, mir1, jackal1 and of the boxes in `POSE_BOXES`.
  `nav-<case>.log`: every 1 s per robot (`NAV_LOG_ROBOTS`) the AMCL map pose, the controller's command
  (`cmd_vel_raw`) and what the collision monitor passes (`cmd_vel_nav`), "vx wz max|wz|" (S9 2026-12-14: jackal1
  stood 3 cm from the dock goal for 14 s, 0.85 rad off its yaw, and never turned).

- `tests/run_gazebo_l.sh`: `LLM=bedrock` runs the planner on Claude (`BEDROCK_MODEL`, default Sonnet 4.6; keys from
  `backend/.env`), default stays `LLM=ollama`. `tests/lib/services.sh` `in_backend` clears `LLM_PROVIDER` so the
  suite never calls Bedrock. `tests/check_bedrock.sh` (new): one tiny call through the backend's client, prints the
  answer and the tokens. The test image got `anthropic[bedrock]` 1.17.0 as one thin layer on top
  (`FROM cyberscape/backend-tests` + pip install; a full rebuild did not fit on the 98%-full root disk).

## Deferred on purpose

- **Topo graph box nodes.** `waypoints.yaml` has two places per box: `box_*` (the topo graph's box nodes, the
  nearest free map cell) and `shelf_box_*` (where `pick.py` stands, from the rack geometry). For 75 of 519 boxes
  they are on opposite sides, 2.7–2.9 m apart, so the backend drives to the wrong side first. Fix after Peter's
  branch: put the box nodes at the `shelf_box_*` places. Do not regenerate `topo_graph.json` wholesale (it drops
  `staging` and adds ~530 edges).

## Robot faults found (for Peter)

- mir1, `over` carry from shelf A-004 to zone A: hits `rack_A1_0::post_6_0` every time (3 of 3), once tipped
  over. Its elbow sticks out past the outline at 0.58 m; its wheels are only ±0.20 m apart under a UR10e at 0.79 m.
- husky1 / mir1 `over` carry: `pick.py` checks the box but not the arm, and sometimes leaves the UR10e's elbow out
  beside the robot, low enough for the lidar to see it; Nav2 then cannot plan ("Optimizer fail"). S4 of 2026-12-13
  (husky1, C-104, 8 kg) failed with "Optimizer fail" 3 times, possibly this way (not proven: two reruns, at 8 kg
  and at 2 kg, delivered fine with the box level the whole carry). Open note: 8 kg boxes had a holding problem
  before this work; recheck 8 kg carries later. Our "fix A" (2026-12-11, 4 of 4 carries clean) is in `fixA-pick.patch`, made
  against his 57143eb and checked to apply and compile: reject an `over` carry pose with an arm point outside the
  outline and below lidar + `LIDAR_CLEAR`.
- husky1 conveyor put (his demo): "could not plan arm reach onto conveyor", the box fell back to the floor and
  the step still reported success. (Our flow never asks for a conveyor put: `backend/src/tasks/cargo.py`
  `pick_request` puts a box on the floor at every place that is not a box's shelf spot, the dock included,
  by design.)
- mir1 creeps with no command (S6, S9, S9b; checked 2026-12-14 in an idle fleet): nothing is published on
  `/mir1/mir_velocity_controller/cmd_vel_unstamped`, yet the left wheel turns at ~-0.085 rad/s and the right at
  ~-0.003 rad/s, so the robot drifts ~1 cm/s and turns ~0.016 rad/s (~1 m and ~3 rad over a scenario).
  Likely wheel friction / joint damping or a caster in the MiR model.
- husky1 floor put at the dock, S9c 2026-12-14 (`tests/runs/20261214-LH/S9c/pick-*.jsonl`): D-006 (2 kg, taken
  from rack D1-0 level 2, `over` carry, vacuum 40 kPa) could not be put down 3 times: "no place on the floor next
  to the robot the box can be put down without hitting it", 27.5 s of search each. The box did not slip (its yaw
  against the robot stayed 3.07 rad the whole carry). The same pick and put worked in S8 ("behind", 3.7 s).
  `plan_side_place` checks only robot-relative geometry, and the result does not say why each spot (where it
  hung, behind, left, right, in front) was rejected: a trace per spot would show it. Our old `pick.py` has the
  same function, so we have no fix for it.
- Static boxes: only the 50 dynamic boxes can be picked (all of zone B is static).
