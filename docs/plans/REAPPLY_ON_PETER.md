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
| M8 | our `warehouse_navigation/scripts/go_to.py` | before `os._exit`: executor shutdown, spin thread joined, node destroyed, `try_shutdown`, `del nav` + `gc.collect()`, `context.destroy()` (5 s timer: never hangs) | its hard exit (our `f5c2829`) left its DDS participant behind; the next process (`pick.py`) often found `/gazebo/model_states` silent for every listener and fell back to ~200 `gz` calls (160 s a pick). Probe 2026-12-21: hard exit 10/20 deaf joins, clean 0/20; real drives 25/60 silences, fixed 0/15; H12 picks 265 -> 18 `gz` calls. Check: no `fastrtps_*` file left in `/dev/shm` after an exit |
| M9 | our `warehouse_navigation/scripts/traffic_guard.py` (test `warehouse_navigation/test/test_traffic_guard_hold.py`, run with python3 in the ROS image) | `BlockClock`: a GO up to `BLOCK_GAP_S` 1.5 s between the other's STOPs does not restart `AWAY_AFTER_S`; no AWAY while `pick.py` runs in the robot's namespace | husky1 crept 2 cm and stopped every ~2.5 s at A-037, so the idle mir1 at `wait_mir1` never stepped aside: 120 s held, H12 timed out. With it: H12 COMPLETED, A-037 pick 116 s (was 247 s), mir1 stepped back 3 x 0.25 m |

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

## Backend and tests of 2026-12-20 to 2026-12-22 (commit `32ac91a`)

- Cameras (M7) and the last-resort picture: `stores/ros/camera_store.py`, `tasks/obstacle_picture.py`,
  `stores/agents/picture_prompt.py`, `stores/llm/messages.py`; pictures in `backend/camera_pictures/` (docker-compose mount).
- No-progress check: `tasks/drive_progress.py`, `drive_watch.py`, `drive_distance.py`; `dispatcher.py` drives through
  `watched_drive`; limits in `helpers/config.py` (`NAV_NO_PROGRESS_M` 1.0, `NAV_NO_PROGRESS_S` 120, 0 = off,
  `NAV_WAIT_LIMIT_S` 300). A 600 s timeout still escalates by code (`test_stress_failures.py`, unchanged).
- `PICTURE_NOTE`: an empty picture proves nothing with `values.no_progress` or `values.closed` (before, Sonnet answered RETRY
  twice in the gate test; replayed with the new note: REPLAN 10/10).
- Gate test: `GATES=1 CASES=LH_H26 bash tests/run_gazebo_l.sh` (`tests/lib/swing_gates.sh`): a fence in front of staging with
  two gates that swing as husky1 comes. Run 1: stopped at 120 s three times, pictures, LLM decided each time.
- Open: the floor put-down at `zone_c` can fail with "no place on the floor next to the robot ..." (gate run 2).

## Backend and tests of 2026-12-22, Parts B and C (not committed)

- Part B, robot positions for the LLM: `helpers/nearest_place.py`, `stores/agents/interpretation/world_state.py`
  (fleet rows get x, y, near), `stores/agents/prompts/live.py`; the benchmark writes positions via
  `benchmarks/pose_bridge.py` (it waits up to 5 s for each robot's first pose).
- Part C, REROUTE: a failed drive gets `values.detours`, 2 or 3 ways round the spot ahead found on the map
  (`stores/topo/spot_lines.py`, `detours.py`, `detour_search.py`, `tasks/detour_offer.py`). Each way is checked with
  Nav2 before it is offered (`tasks/path_request.way_drivable`). The LLM answers REROUTE with "detour": a label
  (`stores/agents/reroute.py`, `triage_dag.py`, `clear_way.py`); a missing label is asked again. The spot is
  saved for the whole fleet for 10 min (`stores/redis/blocked_spots.py`, `blocked:spot:`). The drive goes through the
  via points as one Nav2 compute_path_through_poses path (`tasks/path_request.py`, `detour_path.py`,
  `detour_registry.py`; the dispatcher's `_compute_path` moved there). A normal drive whose path crosses a saved spot
  goes round it with no LLM call.
- Camera: rosbridge cuts a message over 1 MB into fragments, and in the runs every frame came that way, so no
  picture arrived. `camera_store.py` joins them, and reads pixel data given as a list too. H12 run 6: picture in 0.4 s.
- For the LLM: `values.front` (`tasks/front_scan.py`, `stores/ros/scan_store.py`): the nearest lidar hit within 20 degrees
  ahead; H12 run 7: 3.19 m with the low block right in front (the lidar cannot see it). `values.detours.tried`: the
  way an earlier REROUTE took. Rules in `stores/agents/prompts/drive_rules.py` (moved out of `supervisory.py`).
- The lane robots really drive north here: x 7.6 from y 10 to 20 (pose logs; Nav2 plans it straight, 10.0 m), not on
  the map; the map's lines at x 4.6 (not reachable at y 19.5) and x -7 (Nav2 goes over to x -1.3) are not lanes there.
- More fixes from the full REROUTE test (west block at (-7.8, 6.4), runs `tests/runs/20261222-reroute-west*`):
  our `unstick.py` leaves ROS like `go_to.py` (M8): its plain exit crashed ("terminate called") and new listeners then
  got no camera frames and no model_states; a detour is kept to its end by `path_watch.py` (is_path_valid called
  every detour blocked, so it was stopped every 1.4 s); `RosBridgeStore` takes frames to 64 MB (an 85 m path was
  1.1 MB, over the 1 MB default, and the connection died). West run 3: REROUTE A driven, CLEAR_WAY for mir1, then
  the code's own way round the saved spot (no LLM). The LLM replay of the REROUTE question: 5 of 5 REROUTE A.
- West runs 4 to 6 (2026-12-23), fixed in turn:
  - CLEAR_WAY did nothing: `parking/spots.choose_spot` took mir1, 0.07 m from wait_mir1 (-0.8, 4.04), as parked
    already; a robot CLEAR_WAY names now leaves its own wait spot. And the step was claimed again at once, before the
    parker saw the request: CLEAR_WAY now holds it 15 s (`wait_until`, as WAIT does; `clear_way.py`).
  - A detour's progress was measured through the map's via points, which Nav2 had dropped: 42.5 m driven, still "no
    progress". It is now measured along Nav2's own path (`detour["track"]`, `detour_path.path_points`, `drive_watch.py`).
  - West run 5: mir1 parked beside way A; husky1 stopped 1.4 m from it, and Sonnet read the MiR in the picture as "a
    truck" and escalated. Now a robot within 1 m of the spot ahead is named (`values.detours.spot.robot`) and no way
    round it is offered (`tasks/detour_summary.py`, split out of `detour_offer.py`); `robots_near` uses every robot's
    live position, not only `values.seen`'s; the picture note and `drive_rules.py` say a fleet robot looks like a cart
    and an IDLE one gets CLEAR_WAY. Replay of that question: 10 of 10 CLEAR_WAY mir1.
  - West run 6: COMPLETED. REROUTE A, then CLEAR_WAY mir1 (parked at wait_south_west), husky1 reached the dock. GCR
    0.67 only because pick.py's conveyor place of D-006 was PLACED_BADLY (the box fell off the belt), not Part C.
  - Two robots, two blocks (H13, west block plus (2.3, 5.4) on mir1's lane, `tests/runs/20261223-two-robots-h13-2`):
    REROUTE A, then CLEAR_WAY mir1, then husky1's next drive went round the saved west spot by itself (83.5 m). It
    escalated: mir1 never left (its route to wait_south_west runs past husky1, whose route held it: CorridorBusy,
    now logged with `%r` in `parking/park_drive.py`); husky1 got past it anyway, but on the 83.5 m way Nav2 drove it
    into a rack end at (-0.5, -4.5), and with REROUTE and CLEAR_WAY both counted as retries no LLM was asked.
    Open, for the user: CLEAR_WAY to a spot whose route avoids the stuck robot; CLEAR_WAY not counted as a retry.
    Run 1 never placed a block: pick.py NOT_HELD on A-032 three times. H05 escalated on pick.py's shelf place.
  - Not added: "no return to the old spot while the other robot works". When mir1 went back, husky1 was far away and
    off that spot (traffic_guard log), so it would not have helped; CLEAR_WAY to a free wait spot was the fix.
- Test fixture: `BLOCK_AT="x y size height"` in `tests/run_gazebo_l.sh` (`tests/lib/close_place.sh`), and
  `BLOCK_AT2` for a second block at the same time (model `closed_place_2`).
- H12 runs with a 1.4 x 1.4 x 0.25 m block at (-1.25, 16.6), runs 1 to 6 in `tests/runs/20261222-reroute-h12*`.
  The block is too low for husky1's lidar, so Nav2 drives into it.
- Open: the map has no line where the robots really drive north here (x about 7.6), and Nav2 cannot reach its
  x 4.6 line at y 19.5, so no map way avoids that block: H12 run 6 offered none and escalated. Putting the saved spots
  into Nav2's costmap was proposed, and the user decided against it (2026-12-22).

## Backend, tests and pick.py of 2026-12-23: CLEAR_WAY spot, Part D (HANDOVER) (not committed)

- CLEAR_WAY sends the robot in the way to the free wait spot with the shortest Nav2 drive that leaves the stuck
  robot's way: `tasks/parking/clear_spot.py` (`pick_spot`, used by `parker.py`) plans up to 4 free spots
  (`spots.free_spots`, nearest first) and drops a spot on or along the stuck robot's path (`detour_registry.path_of`)
  or near it. A step's first CLEAR_WAY is no retry (`clear_way.py` keeps `attempts`; `values.clear_ways`,
  `robot_work.clear_way_for`). Tests `test_clear_spot.py`, `test_clear_way_db.py`.
- Part D, HANDOVER (plan in `docs/plans/RECOVERY_PLAN.md`): a carrier whose drive with a box fails for good gets
  `values.handover` (`tasks/handover_offer.py`) when `stores/agents/handover_plan.py` finds a free shelf spot (the
  box's own first, then one at least as big, nearest first) that it and another carrier in service can reach. The LLM
  answers HANDOVER (`drive_rules.py`); `stores/agents/handover.py` turns it into a DAG patch: put the box on that spot,
  then a new group `G~ho` (pick it up there, drive to the goal, put it down) with `params.handed_from`.
  `models/handover.py` applies it in one transaction and sends the robot back to IDLE (the user's choice). The
  dispatcher keeps the handing robot off the new group: `HANDED_PENALTY_M` (`tasks/assignment.py`), and
  `tasks/handed_back.py`: no time limit for its pass-over, and a busy carrier counts (H12 handover run 1: husky1's
  route out held mir1's route for 16 s, and after `PASS_OVER_S` husky1 took the pick-up itself). Tests
  `test_handover.py`, `test_handover_db.py` (through the worker, mission COMPLETED), `test_handed_back.py`.
  LLM replays: with the offer 5 of 5 HANDOVER (H13 run 3's pallet question, 5 of 5 ESCALATE without it); a CLEAR_WAY
  question with an offer stays 5 of 5 CLEAR_WAY.
- pick.py (Peter's), only where it was clearly wrong:
  - `place_on_conveyor`: D-006 hung 17 deg in the cups and was released with its lowest corner about 0.2 m above
    the belt, and fell off it (`20261223-reroute-west-6`). Now `lower_to_belt` lowers it straight down first when
    that corner is 5 cm or more above the belt (`result['lowered_to_belt_m']`).
  - `place_on_shelf`'s `room_to_turn`: it always crept forward, and husky1, standing 2.4 rad off and facing the rack,
    drove into it (H05, `drive +0.39 m did not get there`). Now it creeps along the rack's normal as seen by the
    robot (backwards when it faces in), not at all when side-on, and a short creep no longer ends the place.
  - `pick_shelf`: a box standing deeper than flush with the rack face is gripped from that much closer
    (`DEEP_TOL`, `DEEP_MAX`, `DEEP_GAP_MIN`; MiR's 0.34 m limit counts from the box face). H12 handover run 1:
    husky1's put-back left A-037 13 cm deep, and its pick-up was NOT_REACHABLE three times.
- Gazebo, H12 with the block at (-1.25, 16.6) (`tests/runs/20261223-handover-h12`): husky1 stalled at the block, no
  way round was drivable, the offer named box_a_037 for mir1, Sonnet answered HANDOVER, and husky1 put A-037 back
  (PLACED). Then the pick-up went to husky1 itself (fixed above, `handed_back.py`) and was NOT_REACHABLE (the deep
  box, fixed above): ESCALATED.
  - Run 2 (`-h12-2`): on the drive back to the spot Nav2 turned husky1 into a rack end (camera: its front in a
    rack's lowest shelf), and the offer named that same spot again; the LLM's second HANDOVER was refused (the spot
    node quarantined) and it escalated. Now `handover_plan` refuses a handover from a handover's own steps (`~ho`:
    their new keys would clash) and never offers the goal the robot could not reach (`test_handover_twice.py`).
  - Run 3 (`-h12-3`): the whole hand-over worked: HANDOVER, husky1 put A-037 back (PLACED, 4.6 cm deep), left for
    wait_south_west, mir1 drove there and picked it up (CARRYING, `box_deep_m` 0.007). Then mir1's drive to the
    dock failed ("Nav2 found no path to dock"); the cause, seen in run 4, is below. First fix: the offer names only
    robots Nav2 can drive from the spot to the goal (`tasks/handover_reach.py`, `use_start` from the spot;
    `test_handover_reach.py`); with none left, no offer.
  - Run 4 (`-h12-4`): the check passed mir1 (the failing robot's spot is saved only with the HANDOVER, so the check
    did not know it), and mir1's drive to the dock failed before it moved: its straight path crossed the saved spot,
    and Nav2's path along the code's shortest way round (37.6 m) still passed it, so it was refused; way B (83.3 m)
    was never tried, and the LLM, asked about a made-up spot 1 m ahead of mir1, escalated (5 of 5 in a replay, also
    with a rule sentence added, so that was taken out again). Now `request_path` tries every way round in turn,
    shortest first (`tasks/saved_spot_ways.py`, `test_saved_spot_ways.py`), and the handover check counts the spot
    ahead of the failing robot (`blocked_spots.offered_spot`) and accepts a path through a spot when the map has a way
    round it.
  - Run 5 (`-h12-5`): the hand-over worked to the end. HANDOVER; husky1 put A-037 back (PLACED); mir1 picked it up,
    its straight path to the dock crossed the saved spot, the shortest way round (37.6 m) was refused and the next
    one (83.3 m) driven, and A-037 went onto the conveyor (PLACED_ON_CONVEYOR); mir1 then delivered D-006 too. GCR
    0.667: husky1 took A-042, and during that shelf pick its map-to-base transform jumped about 54 m (its global
    costmap: "Sensor origin at (54.76, 14.57) is out of map bounds"; AMCL's topic still had (0.84, 5.40), Gazebo
    the same), so Nav2 could plan nothing from there ("start position is off the global costmap") and it
    escalated. Not Part D: the arm hit the rack across the aisle (fixed, see below).

## Simulator, map and Part E of 2026-12-23, evening (not committed)

**husky1 thrown during a shelf pick** (H12 handover run 5, A-042; H08 of 2026-12-16, A-052; the "54 m jump"). Not
odometry: Gazebo itself had the robot 3.48 m high and upside down. When it swung the held box over itself, its wrist
went into the rack across the 2 m aisle; `pick.py` checked only its own rack.
- `pick.py`: `Task.off_racks` checks the arm at its real thickness against every rack, for the swing in and the carry;
  a plan that is clear of all racks comes first, the old one is the fallback. Parking brake while it plans.
  `racks.py`: `Racks.outlines()` (so `backend/data/box_catalog.json` has a new source hash).
- `ground_truth_localization.py`: uses only the yaw of the pose. A tilted robot was placed tens of metres off.
- One-robot Gazebo picks of A-037, A-042 and A-052 with husky1: 3 of 3 CARRYING, box tilt 0 degrees, no throw.

**The fleet map** (`backend/data/topo_graph.json`), new script `warehouse_navigation/scripts/fit_topo_to_map.py`, run it
after `generate_topo_graph.py`; `--check` only reports. 37 aisle points were inside walls, racks and pallets, and the
real corridors between the racks were missing: the generator does not turn the size of zone B's and D's racks by their
yaw. 86 points moved, 12 lines through obstacles removed, 84 lines, 8 crossings and 8 points
in the outer corridors added. Boxes,
docks and wait places did not move. A way on the map was 1.66 times the real drive on
the median (13.5 at worst), now 1.16 (1.9 at worst). The rules are in the script's docstring. Zone D's aisles are dead ends to the west (0.6 m between racks and wall).
- Each box hangs on the corridor a robot picks it from (`waypoints.yaml` shelf_<box>); 110 of 519 hung on the aisle
  behind their rack. Of 1419 choices between two idle robots the old map took the farther one 699 times, now 40.
- The detour tests start in the corridor east of zone D now; the old start was in one of these dead ends.
- H12 with the middle corridor blocked, run 1 (`20261223-map-h12-1`): A-037 picked with no throw, REROUTE through the
  east corridor, then ESCALATED 1.3 m from the dock. The way's last via point was 2.7 m from the dock, a 35 degree
  corner right before the goal: husky1 slid past it towards the conveyor and Nav2's controller found no path out.
  `stores/topo/detours.py via_points` now keeps 3 m off the goal too.
- Run 2 (`20261223-map-h12-2`), same block, after that fix: COMPLETED, SR 1, GCR 1, 949 s. REROUTE A (27.5 m), and all
  three boxes on the conveyor: A-037 and D-006 by husky1, A-042 by mir1. No robot tilted. Two supervisor and planner
  calls. HANDOVER and Part E were not needed.
- H13 with the west block (`20261223-map-h13-1`), boxes joined to their own corridor: COMPLETED, SR 1, GCR 1, 825 s.
  A-032 held at the first pick. husky1 met the block, drove a REROUTE through the gap at y -1.15 and stayed 3.5 m or more
  from the rack end of `20261223-two-robots-h13-2`. mir1 delivered A-042. The second block, (2.3, 5.4), was not placed:
  `close_after_picks` waits until no robot is within 4 m, and jackal1's home is 2.7 m away.
- **Two robots stuck at the same time**, `LH_TWO_STUCK` (A-037 to the dock, A-060 to zone B; two dock deliveries never
  drive at once, the dock's route is reserved), `20261223-two-stuck-2`: `BLOCK_AT="-1.25 16.6 1.4 0.25"`,
  `BLOCK_AT2="11.4 -6.0 2.2 0.25"`. Both stood at their block from about 23:56 to 23:58; the LLM chose way A for each,
  18 s apart. COMPLETED, SR 1, GCR 1, 478 s, no tilt, robots never nearer than 6 m. In run 1 mir1 took the southern
  way to zone B and missed its block at (21.2, 5.6): COMPLETED, 473 s, husky1's REROUTE only.
- **Part E in Gazebo**, `LH_ASK_PERSON` (mir1 out of service, a 1.4 m block on the dock), `20261223-ask-person-1`:
  `PERSON_QUESTION_S=300 PERSON_ANSWERS="maybe, I'm not sure|yes, go ahead"`; `tests/lib/answer_person.py` plays the
  person through the real `/questions` routes. husky1 waited with the box, asked for staging, asked again after
  "maybe", and put the box down at staging after "yes". COMPLETED, 341 s; SR 0 only because the goal list says dock.
  The first question named a map point (`cross_D_v-7_n160`): `stores/agents/plain_question.py` now turns map names into
  places a person knows, before the LLM writes and in what it wrote. Replaying that question to Sonnet showed a gap: the
  next question could ask about another place while the saved one stayed, so a yes could go to the wrong place. A yes
  now counts only when the LLM names the saved place; else it is asked again (15 of 15 right with Sonnet, no Gazebo rerun).

**Part E**, a person approves another place (`RECOVERY_PLAN.md`): `stores/agents/ask_person.py` (asks, hooked in
`supervisory.py` where a triage escalates), `person_answer.py` (reads the answer), `new_places.py` (the places),
`prompts/person.py`, `models/person_questions.py` (the talk, in the failed task's `params.question`; the sweep leaves it
alone while it waits). `GET /questions`, `POST /questions/{id}/answer` with `{"text", "admin_token"}`. The benchmarks set
`PERSON_QUESTION_S=0`: nobody answers there. Tests `test_person_question.py`, `test_person_question_db.py`.

## pick.py of 2026-12-24: the right shelf (not committed)

Boxes went onto the rack across a 2 m aisle, mir1 turned too far, and husky1 hit the rack across the aisle. All changes,
tests and the ways back: `docs/plans/PICK_CHANGES.md`; the patch: `docs/plans/pick-shelf-2026-12-24.patch`. Test:
`warehouse_gripper/test/test_shelf_spot.py` (python3 in the ROS image). `tests/run_robots.sh`: jackal1 picks D-129.

## Still open

- `20261224-shelf-b-h05`: husky1's `arm_controller` was active, but no program could reach it from the start of the fleet
  (`arm_pose.py` too). Seen once, cause not found. The mission escalated after that one error.
- `20261224-shelf-b-lh_two_stuck`: husky1 stalled for a moment at (-8.2, 5.3) on its way to the dock with nothing in its
  way, and went on after a RETRY. It has stopped at that corner before, often because of a test block.

- Found in the Part C runs (2026-12-23). Fixed in pick.py since (see above): the conveyor drop of D-006 and the
  shelf place at A-043's spot (H05). NOT_HELD on A-032 three times
  (`20261223-two-robots-h13`, the arm's swing pushed the box 4.4 cm in): 2 of 2 one-robot picks CARRYING with
  `Task.off_racks`, the box not moved before the grip. Nav2 drove husky1 into a
  rack end at (-0.5, -4.5) on the code's 83.5 m way round a saved spot (`20261223-two-robots-h13-2`): Nav2's own
  controller and costmap at a rack corner (Peter's Nav2 settings); the no-progress check catches it. The old map had no
  gap between the racks at y -1.15; from the same place the fitted map gives 39.4 m, not past that rack end.
- Two robots, H13 run 3 (after the shortest off-the-way spot and the free first CLEAR_WAY): REROUTE A, CLEAR_WAY
  (no retry used), mir1 parked at wait_south_west on its 3rd try once husky1 stepped aside, then the code's way round
  the saved spot ended at that pallet and Sonnet escalated (no way round it). Only one free spot passed the check.
- The benchmark goals ask for type `husky`, so S10 cannot score SR 1 while mir1 carries a box (see Results).
- gzserver can die by itself: `boost::shared_ptr<gazebo::transport::Connection>` assertion, exit code -6. Seen on
  2026-12-13, 2026-12-14 (also S9d) and in `S10_sonnet_pickfix`, so it is older than the 2026-12-15 changes. Suspected, not
  proven: the many short `gz model` calls (`pick.py`, and the old pose log of `tests/run_gazebo_l.sh`, 5 every 3 s).
- S10f: jackal1's drive to `wait_dock` ended with status 6, about 0.4 m from the spot. It was out of the way there, but
  mir1 got its route ~22 s after jackal1 set off (S10e: ~11 s).
- S9 has not been run on the merged code.
- A robot whose next step waits for a retry can be sent to park (seen in S9d).
- `CHANGES.md`, `PLAN.md` and `changes.patch` do not cover the 2026-12-15 changes yet.
