# Re-apply our changes on Peter's next branch

Written 2026-12-15 for Claude, for when Peter pushes again to `origin/Feature/Hetro-World`.
Base of everything here: Peter's `dd6b88b`, our save point `3f17780` (branch `final_final_final`, pushed).
The work itself: folder `/mnt/docker-extra/work/peter-merge`, branch `peter_dd6b88b_merge`, **not committed yet**.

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
| `warehouse_gripper/scripts/pick.py` | Peter | his, byte for byte |
| `nav2_params.yaml`, world, demo scripts, `shelf_easy_boxes.yaml` | Peter | his |
| `warehouse_mir/urdf/mir.urdf.xacro` | Peter, 2 edits of ours (user allowed it) | M1 and M2 below |
| `warehouse_navigation/scripts/other_robots.py` | Peter, 1 edit of ours (approved) | TF relay off by default (`CHANGES.md`) |
| `warehouse_husky/launch/husky.launch.py`, `warehouse_jackal/launch/jackal.launch.py` | shared | our `_robot_actions`; keep his `gz_plugin_path` step before gzserver |
| `warehouse_gripper/src/parking_brake.cpp`, `warehouse_husky/urdf/ur_arm.urdf.xacro` | shared | `hold_idle` (M1) |
| `warehouse_navigation/launch/navigation.launch.py`, `scripts/generate_waypoints.py`, the `CMakeLists.txt` files, `config/waypoints.yaml` | shared | keep both sides |

## Simulator changes of 2026-12-15

| # | Where | Change | Why, and what showed it |
|---|---|---|---|
| M1 | `parking_brake.cpp`, `ur_arm.urdf.xacro`, `mir.urdf.xacro` | new SDF option `<hold_idle>` (default false); the MiR passes `hold_idle="true"`: "no brake" then means the park brake, so it is held whenever no drive command came for 0.5 s | the MiR slid while standing. Alone for 30 s: 0.218 m with its arm, 0.028 m without, 0.000 m with this |
| M2 | `mir.urdf.xacro` | caster collision radius is the full wheel radius (Peter: 0.005 less) | the casters hung 5 mm above the floor; slide 0.218 -> 0.100 m. **Suspect in the open reversing fault below** |
| M3 | `navigation.launch.py`, `turn_boost.py` | turn boost for the MiR too: `min_turn` 0.35, `min_command` 0.04 (Jackal 0.8 / 0.1) | slow turns at a goal slid it off the spot |
| M4 | `pick_bridge.py` | parks the robot after each request; the timer that parked it again every 5 s is gone | a robot parked while it drives froze (2 of 6 drives arrived) |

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

Tests: `test_arrival.py`, `test_park_brake.py`, `test_parking_dock.py`, `test_clear_path.py`, `test_route_drive.py`; changed
`test_parking.py`, `test_fixed_boxes.py`, `test_planning_easy.py`. `dispatcher.py` is 704 lines; its number in
`c6_size_allowlist.txt` only goes down.

## Results (2026-12-15)

- Backend suite: 538 passed, 1 failed (`test_cancel_flow_folder_passes_the_independent_reviewer`, an old failure).
- Smoke: 5 of 5 stages, before B5 to B9 and M1 to M3.
- S10c (before B6 to B9): COMPLETED in 650 s, both boxes delivered; mir1 moved 0.000 m while idle.
- S10d (with B6 to B9): COMPLETED in 548 s, both boxes delivered, no failed drive and no retry. husky1 set off about
  10 s after mir1 left the dock (S10c: over 2 minutes). mir1's dock drive took about 38 s (S10c: 72 s): it passed the
  dock point more than 0.25 m off, then had to turn back. jackal1's route was refused 79 times while mir1 held the dock
  area during its pick. Logs: `tests/runs/20261215-merge3/S10c` and `S10d`.

## Still open

- **The MiR barely moves in reverse.** Told -0.18 m/s it does about 0.03 m/s, sliding sideways in a curve. After a pick
  this costs ~52 s (`pick.py`: "drive -0.58 m pushed -0.40 m sideways: stopped"). Forward is fine. Cause unknown. It was
  weak before our changes (2026-12-14: told -0.22, did about -0.06); M1 or M2 may have made it worse. Next: the MiR alone
  in an empty world, reversing with old and new casters, with and without `hold_idle`, arm in its carrying pose.
- S9 has not been run on the merged code.
- A robot whose next step waits for a retry can be sent to park (seen in S9d).
- `CHANGES.md`, `PLAN.md` and `changes.patch` do not cover the 2026-12-15 changes yet.
