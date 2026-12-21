# Re-apply our changes on Peter's next branch

Written 2026-12-15 for Claude, for when Peter pushes again to `origin/Feature/Hetro-World`.
Base of everything here: Peter's `dd6b88b`, our save point `3f17780` (branch `final_final_final`, pushed).
The work itself: folder `/mnt/docker-extra/work/peter-merge`, branch `peter_dd6b88b_merge` (pushed; merge commit `1cb0fae`,
M5 and B10 are in `2575fec`, after it).

`CHANGES.md` describes the older changes (LLM pipeline, fleet, parking, Bedrock) and the merge of 2026-12-14. This file
adds what came after that merge and says how to carry everything over.

| File | Holds |
|---|---|
| `reapply-sim.patch` | every change under `Sim/` against Peter's `dd6b88b` (old and new), without the generated `waypoints.yaml` |
| `reapply-backend.patch` | every `backend/` change since `3f17780`, new files included, without the generated `box_catalog.json` |

## How to re-apply

1. The user commits the current state first (Claude does not commit). `docs/` is git-ignored: `git add -f docs/plans/...`.
2. `git fetch`, then read what Peter changed: `git diff --stat dd6b88b origin/Feature/Hetro-World`.
3. New branch from ours, then `git merge --no-commit origin/Feature/Hetro-World`. Git carries over every file Peter did not
   touch. The patches are the fallback and the reference, not the first choice.
4. Go through "Files where Peter and we meet" below, also the ones git merged without a conflict.
5. If Peter fixed the same fault himself, take his fix, drop ours and repeat the test named here.
6. World or box positions changed: run `generate_waypoints.py`, then `scripts/build_box_catalog.py`. Check that the
   boxes of the tests (A-037, D-006, C-104, A-004) are still movable. Do **not** regenerate `topo_graph.json`
   (it would lose `staging` and the wait nodes).
7. Test in this order: full backend suite, smoke (`tests/run_robots.sh`), MiR standing still 30 s, S10 with Ollama and GUI.

## Files where Peter and we meet

| File | Whose | Rule |
|---|---|---|
| `warehouse_gripper/scripts/pick.py` | Peter, 1 edit of ours (approved 2026-12-15) | M6 below; otherwise his, byte for byte |
| `nav2_params.yaml`, world, demo scripts, `shelf_easy_boxes.yaml` | Peter | his |
| `warehouse_mir/urdf/mir.urdf.xacro` | Peter, 3 edits of ours | M1, M2 and M5 below. The user allows changes to Peter's files in our branch when clearly better and the fleet flow is unaffected |
| `warehouse_navigation/scripts/other_robots.py` | Peter, 1 edit of ours (approved) | TF relay off by default (`CHANGES.md`) |
| `warehouse_husky/launch/husky.launch.py`, `warehouse_jackal/launch/jackal.launch.py` | shared | our `_robot_actions`; keep his `gz_plugin_path` step before gzserver |
| `warehouse_gripper/src/parking_brake.cpp`, `warehouse_husky/urdf/ur_arm.urdf.xacro` | shared | `hold_idle` (M1) |
| `warehouse_navigation/launch/navigation.launch.py`, `scripts/generate_waypoints.py`, the `CMakeLists.txt` files, `config/waypoints.yaml` | shared | keep both sides |

## Simulator changes of 2026-12-15

| # | Where | Change | Why, and what showed it |
|---|---|---|---|
| M1 | `parking_brake.cpp`, `ur_arm.urdf.xacro`, `mir.urdf.xacro` | new SDF option `<hold_idle>` (default false); the MiR passes `hold_idle="true"`: "no brake" then means the park brake, so it is held whenever no drive command came for 0.5 s | the MiR slid while standing. Alone for 30 s: 0.218 m with its arm, 0.028 m without, 0.000 m with this |
| M2 | `mir.urdf.xacro` | caster collision radius is the full wheel radius (Peter: 0.005 less) | the casters hung 5 mm above the floor; slide 0.218 -> 0.100 m. Not the cause of the reversing fault: that was the same with casters 0, 1 and 5 mm up |
| M3 | `navigation.launch.py`, `turn_boost.py` | turn boost for the MiR too: `min_turn` 0.35, `min_command` 0.04 (Jackal 0.8 / 0.1) | slow turns at a goal slid it off the spot |
| M4 | `pick_bridge.py` | parks the robot after each request; the timer that parked it again every 5 s is gone | a robot parked while it drives froze (2 of 6 drives arrived) |
| M5 | `mir.urdf.xacro`, `mir_250_act_wheel_inertia` | drive wheels' inertia about the axle 0.005 -> 0.2 kg m2 (motor and gearbox) | the MiR barely reversed with a box. Gazebo sets wheel speeds directly, so a wheel pushes only as hard as its inertia; the simulated weight of the UR10e pushes the robot about, depending on the arm pose, and the near-weightless wheels gave way. Recorded carry pose, reverse 1.44 m: 0.73 m before, 1.39 m after; slow turn slid 0.60 m, now 0.00 m. With a weightless arm the fault was gone too |
| M6 | `pick.py`, `state_pose` | a first `/gazebo/model_states` message that comes after the 2 s wait is used; before, the pick asked `gz model` to its end | husky1's pick took 197 s (S10c), 282 s (S10d), 358 s (S10_sonnet) when it was late, else ~99 s. `S10_sonnet_pickfix`: late, 17 `gz` calls, then 505 topic reads, 128 s |
| M7 | `mir_gazebo.urdf.xacro` (also our `husky_lidar.urdf.xacro`, `jackal_gazebo.urdf.xacro`; new `warehouse_husky/urdf/front_camera.urdf.xacro`) | 3 lines at the end: include `front_camera.urdf.xacro` and `<xacro:front_camera parent="laser_link" xyz="0.05 0 0.06" />`, a 480x360 camera at 2 Hz on `/<ns>/camera/image_raw`, visual only (no collision, so lidar and contact sensors are unchanged) | 2026-12-20: the backend takes one picture when a drive failed for good and shows it to the supervisor LLM (`tasks/obstacle_picture.py`, `stores/agents/picture_prompt.py`). Gazebo H26 run 3: Sonnet saw the block and answered REPLAN to zone C |

M5 test: arm pose while carrying D-006 = [-2.818, -3.896, 2.144, 4.893, -1.871, -1.571]. Other poses hide the fault.
M1 to M3 together: 9 of 9 trips with the fleet; brake only 6 of 9; none 2 of 9 (one round each).

## Backend changes after the merge

| # | Where (`backend/`) | Change | Why |
|---|---|---|---|
| B1 | `src/tasks/arrival.py` | Peter's "close enough" rule: a drive Nav2 aborts within 0.5 m of its goal has arrived (not timeouts) | husky1 stalled 6 cm from A-037 |
| B2 | `src/tasks/parking/brake.py`, `dispatcher.py`, `parker.py` | brake released only once the route is reserved (3 tries), parked after each drive and while idle; only with `ROBOT_CARGO` | refused routes left the brake off; one slow answer used to disable it for good |
| B3 | `data/topo_graph.json`, `parking/spots.py`, `parking/park_drive.py` | shared wait spot `wait_dock` (-4.0, 25.5) with an edge to `dock`; a robot asked to leave takes the nearest free spot; a refused parking drive is retried after 5 s | jackal1 had to cross everyone's routes to leave the dock |
| B4 | `parking/goal_wait.py`, `parking/spots.py` | a held goal counts as free once the other robot is 1.5 m away | husky1 drove into jackal1 |
| B5 | `parking/clear_path.py`, `dispatcher.py` | a route is not reserved through an idle robot: it is asked to leave first, for 30 s at most | S10b deadlock at the dock |
| B6 | `src/tasks/route_drive.py`, `route_progress.py` | the route is freed behind a moving robot, except the last 2 m | mir1 kept the dock reserved until it had parked; husky1 was refused 44+ times |
| B7 | `parking/goal_wait.py` | waiting for a robot that works at the goal does not fail after 120 s; an idle one there still does | husky1 lost a retry while mir1 was unloading |
| B8 | `parking/costmaps.py`, `dispatcher.py`, `goal_wait.py` | costmaps cleared after such a wait and after each plan that found no path | husky1 found no path six times after mir1 had left (stale marks are the likely cause, not proven) |
| B9 | `route_drive.py` | a drive to a `dock` or `wait` node ends within 0.25 m, whatever the heading | mir1 was at the dock after 10 s, then shuffled 62 s to face one way |
| B10 | `data/topo_graph.json` | second shared wait spot `wait_dock_2` (2.5, 26.0), edge to `dock` | `wait_dock` was taken by jackal1, so mir1 went home against husky1, which waited ~90 s |

Tests: `test_arrival.py`, `test_park_brake.py`, `test_parking_dock.py`, `test_clear_path.py`, `test_route_drive.py`; changed
`test_parking.py`, `test_fixed_boxes.py`, `test_planning_easy.py`. `dispatcher.py` is 704 lines; its number in
`c6_size_allowlist.txt` only goes down.

## Results (2026-12-15)

- Backend suite: 539 passed, 1 failed (`test_cancel_flow_folder_passes_the_independent_reviewer`, an old failure).
- Smoke: 5 of 5 stages, before B5 to B9 and M1 to M3.
- S10c (before B6 to B9): COMPLETED in 650 s, both boxes delivered; mir1 moved 0.000 m while idle.
- S10d (with B6 to B9): COMPLETED in 548 s, both boxes delivered, no failed drive and no retry. husky1 set off about
  10 s after mir1 left the dock (S10c: over 2 minutes). mir1's dock drive took about 38 s (S10c: 72 s): it passed the
  dock point more than 0.25 m off, then had to turn back. jackal1's route was refused 79 times while mir1 held the dock
  area during its pick. Logs: `tests/runs/20261215-merge3/S10c` and `S10d`.

- S10e (with M5 too): COMPLETED in 520 s, both boxes delivered, no failed drive. mir1's pick 81 s (S10d 121 s), its dock
  drive 8 s (S10d 37 s), the back-out straight (0.57 m, ~4 s instead of ~52 s).
- S10f (with B10 too): COMPLETED in 467 s, both boxes delivered, no failed task. mir1 went to `wait_dock_2`, and husky1 had
  its route 13 s after mir1 set off from the dock (S10e: 79 s). One run each, so the totals are only a guide.
- `S10_sonnet` (same code, planner Claude Sonnet 4.6 on Bedrock): COMPLETED in 558 s, both boxes delivered. The plan is
  right on the first try: only D-006 waits for the truck check (qwen2.5:7b also makes A-037 wait). Plan 5.6 s, qwen 25.4 s.
- Every finished S10 run scores SR 0, and that is the benchmark, not the planner: `unload()` in `benchmarks/scenarios/model.py`
  accepts a delivery only by a robot of type `husky`, and mir1 delivers D-006. Read `plan_accepted` and `runtime` instead.
- `S10_sonnet_pickfix` (with M6): not finished, gzserver died while husky1 put A-037 down (see below).
- `S10_sonnet_pickfix2` (M6, and the pose log of `tests/run_gazebo_l.sh` from the topic instead of `gz model`): COMPLETED in
  441 s, both boxes delivered, no failed task, right plan. The first message was on time here (5 `gz` calls, 104 s pick).
  mir1 got the route before jackal1, so it had to leave the dock area with D-006, let jackal1 check, and come back.

## Still open

- The benchmark goals ask for type `husky`, so S10 cannot score SR 1 while mir1 carries a box (see Results).
- gzserver can die by itself: `boost::shared_ptr<gazebo::transport::Connection>` assertion, exit code -6. Seen on
  2026-12-13, 2026-12-14 (also S9d) and in `S10_sonnet_pickfix`, so it is older than the 2026-12-15 changes. Suspected, not
  proven: the many short `gz model` calls (`pick.py`, and the old pose log of `tests/run_gazebo_l.sh`, 5 every 3 s).
- S10f: jackal1's drive to `wait_dock` ended with status 6, about 0.4 m from the spot. It was out of the way there, but
  mir1 got its route ~22 s after jackal1 set off (S10e: ~11 s).
- S9 has not been run on the merged code.
- A robot whose next step waits for a retry can be sent to park (seen in S9d).
- `CHANGES.md`, `PLAN.md` and `changes.patch` do not cover the 2026-12-15 changes yet.
