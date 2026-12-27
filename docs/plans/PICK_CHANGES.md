# Changes to pick.py, and how to go back

File: `Sim/ros_ws/src/warehouse_gripper/scripts/pick.py`. Run every command from the root of the project.

| Version | Commit | What it is |
|---|---|---|
| Peter's original | `dd6b88b` (2026-12-14) | his last version, before any change of ours after the merge |
| Before the shelf fix | `f0cae55` (2026-12-24) | with our changes of 2026-12-19 and 2026-12-23 |
| Shelf fix | not committed when this was written | with changes 1 to 3 below; also saved as `docs/plans/pick-shelf-2026-12-24.patch` |

## Go back

Each command replaces `pick.py` in the working folder. Changes to it that are not committed are lost, so commit or copy
them first.

Back to the version before the shelf fix:

    git checkout f0cae55 -- Sim/ros_ws/src/warehouse_gripper/scripts/pick.py

Back to Peter's original (the problems listed below come back too):

    git checkout dd6b88b -- Sim/ros_ws/src/warehouse_gripper/scripts/pick.py

Put the shelf fix back after returning to `f0cae55`:

    git apply docs/plans/pick-shelf-2026-12-24.patch

After any of these, restart the simulation. `test/test_shelf_spot.py` tests change 1, so it fails on the older versions.

## The shelf fix of 2026-12-24

| | Problem | Change | Turn off only this one |
|---|---|---|---|
| 1 | mir1 put A-042 on the rack across the 2 m aisle in 5 of 6 tries and reported PLACED. `--spot` was ignored and the nearest rack was used | `--spot` is read: `shelf_of_spot`, `semantic_boxes`, `SPOT_OFF`. The box goes to the requested place, or a free one within 0.25 m. The robot must stand in front of it. The result has `off_spot_m` | in `place_on_shelf`, change `if args.spot:` to `if False:` (2 places), and `if args.spot and on is not None:` to `if False:` |
| 2 | mir1 went on turning 0.05 to 0.08 rad after every turn, so its boxes stood crooked | `ROTATE_W`: the slowest turn of `mir` is 0.1 rad/s (was 0.5). It is straightened again after it stands off from the rack | set `'mir'` in `ROTATE_W` back to `(0.5, 1.0)` |
| 3 | husky1 held a box over itself with its wrist 0.17 m ahead of the robot, hit a post of the rack across the aisle and was thrown (H05) | `clear_of_rack_across`, `Task.off_racks_at`, `bases` in `plan_side_carry`: the arm first swings to a pose that is clear of every rack. If there is none, the place is refused and the robot has to come again | in `place_on_shelf`, delete the line `q_now = clear_of_rack_across(...)` |

What they touch: changes 1 and 3 only putting a box on a shelf, by any robot. Change 2 every small turn `pick.py` makes with
mir1 (pick, shelf, conveyor, floor). Nav2, its settings and the maps are not changed.

## The grip fix of 2026-12-24 (after the shelf fix)

husky1 got no suction on D-038 (H01, NOT_HELD, then NOT_REACHABLE twice). The cups were fine: from 0.37 m its elbow swung
into the box, pushed it 8 cm in and turned it 11 degrees, so the plate touched one corner only.

| | Change | Turn off only this one |
|---|---|---|
| 4 | husky1 stands 0.40 m from the rack, within 0.02 (was 0.39, within 0.03) | set `SHELF_GAP['ur10e']` and `GAP_TOL['husky']` back |
| 5 | The arm takes a way that keeps the elbow 3 cm off the box if there is one, on the pick and when folding back after a place: `Task.off_box`, `BOX_ROOM` | let `off_box` return True |
| 6 | A box that stands turned is gripped square to its own face, and the plate starts farther out so its corner stays out of the rack: `Shelf.box_face`, `Shelf.pre_out`, `TURNED` | set `TURNED = (9, 9)` |
| 7 | One second try from where the box stands now, if the arm pushed it more than 1 cm or the cups did not hold it. The result has `second_try` | delete the two `if ... 'second_try' not in result:` blocks in `pick_shelf` |

Undo only the grip fix and keep the shelf fix: `git apply -R docs/plans/pick-grip-2026-12-24.patch`

Tests, one robot without Nav2, each a pick and the place after it:

| | Before | With the fix |
|---|---|---|
| husky1 on D-038 from the exact pose of the H01 failure | 0 of 2 held | 1 of 1 with the final planner, 2 of 2 with an earlier one |
| husky1 on D-038 already pushed 7 cm in and turned 11 degrees | not tried | 1 of 1 |
| husky1 on A-037, A-043 (2 m aisle), D-006, D-038 from 10 cm to each side | not tried | 6 of 6 |
| first try spoilt on purpose (box pushed; no vacuum) | no second try existed | 2 of 2 held on the second try |
| mir1 on A-042, jackal1 on D-033 | held | 2 of 2 held |

All of the final-planner picks were also put back within 4 cm of their place. One A-037 box was pushed 10 cm deeper by the
folding arm before change 5 covered the place too, and 0 cm after it.

Whole fleet with Nav2: `tests/run_robots.sh` 19 passed, 0 failed (`20261224-172243-robots`). H01 with the grip fix alone (`20261224-hard-watch2-h01`) stopped on
the tipped box, see the next section.

## The tipped box and the faster alignment of 2026-12-24 (after the grip fix)

In H01 mir1 turned D-006 over on the way to the carry pose, and the mission stopped because it could not be put on a shelf.
`Kinematics.ik` measured the turning error in a way that is also zero when the tool is turned by 180 degrees, so now and then
it returned a turned-over arm pose. The arm went exactly there; it hit nothing.

| | Change | Turn off only this one |
|---|---|---|
| 8 | `Kinematics.ik` refuses a turned-over pose | in `ik`, return `q` without the `np.trace` condition |
| 9 | After the swing to the carry pose of a shelf pick the box must still be flat within `FLAT` (15 degrees), else the pick ends with an error | set `FLAT = 181` |
| 10 | **Off since the throw below.** husky1 does not move along the rack (20 to 40 s) for a box up to 0.28 m to the side when the arm has a clean way to it: `SIDE_REACH_PICK`, `reaches_from` | it is off: `SIDE_REACH_PICK = {}` |
| 11 | `plan_shelf_grip` also keeps the upper arm and the forearm off the rack while the arm holds the box, not only on the way there | delete `held` from the two conditions |

**Commit `6b744f8` still has change 10 on and not change 11: do not run it.** In the second H01 run with it
(`20261224-hard-watch4-h01`) husky1 skipped the line-up at 0.23 m to the side, took an arm posture with its upper arm 1 cm
in the rack, and was thrown onto the racks when it pulled D-038 out. Repeated 1 cm closer: jolted and tipped by 19 degrees;
with change 11, 0.1 degrees. Within 0.14 m to the side the arm stays at least 9.6 cm off the rack with either version.

With changes 1 to 9 and 11, and 10 off: one robot 6 of 6 (all three robots), `tests/run_robots.sh` 19 passed, 0 failed
(`20261224-204925-robots`), H01 completed twice in a row (`20261224-hard-watch5-h01`, `20261224-hard-watch6-h01`), 8 picks and
8 places right on the first try, boxes within 5 cm of their places, no robot tilted.

Undo only this: `git apply -R docs/plans/pick-tipped-box-2026-12-24.patch`. To undo the grip fix as well, undo this one first.

Tests, one robot without Nav2:

| | Result |
|---|---|
| arm poses offered by the planner, 10 recorded picks | old code 1 turned over of 311, new code 0 of 310 |
| mir1 on D-006 from the pose of H01 | held flat, placed 4 cm from its spot |
| husky1 on A-037 from the crooked pose of H01 | 72 s (122 s in H01), held and placed |
| husky1 from three more sideways starts | 3 of 3 held and placed; 2 without the line-up (60 and 61 s), 1 with it (85 s) |
| the wrong arm pose sent on purpose | reported: tipped over by 173 degrees |

Whole fleet with Nav2 and the final file: `tests/run_robots.sh` 19 passed, 0 failed (`20261224-195512-robots`); H01 completed in
794 s, 4 picks and 4 places right on the first try, boxes within 4 cm of their places (`20261224-hard-watch3-h01`).

## Our earlier changes (`dd6b88b` to `f0cae55`)

| Commit | Problem | Change |
|---|---|---|
| `dc367ed` | a late first message from Gazebo made a pick take 197 to 358 s | `state_pose` uses the message when it comes |
| `5a2dc97` | the arm hit the rack across the aisle while swinging a box, and the robot was thrown | `Task.off_racks`, `ARM_THICK`, `RACK_ROOM`: swings that keep the arm off every rack come first |
| `5a2dc97` | a box standing deep on its shelf could not be gripped | `DEEP_TOL`, `DEEP_MAX`, `DEEP_GAP_MIN`: the robot comes closer |
| `5a2dc97` | husky1 rolled towards the rack while the arm was planned, and pushed the box | the park brake is on while planning |
| `5a2dc97` | a robot facing the rack drove forward into it before a shelf place | `room_to_turn` drives backwards then |
| `5a2dc97` | a tilted box was let go too high and fell off the conveyor | `lowest_corner_z`, `lower_to_belt`: it is lowered first |

## The dock fix for jackal1 of 2026-12-25

In H24 jackal1 stopped 0.37 m to the side of the dock belt. Its arm could not reach the middle of the belt, so it put D-129
on the floor.

| | Change | Turn off only this one |
|---|---|---|
| 12 | jackal1 only, and only when the arm cannot reach the middle of the belt: the box goes 5 or 10 cm off the middle, on the robot's side. The result has `box_off_centre_m` | set `BELT_OFF_M = {}` |

Undo: `git apply -R docs/plans/undo-2026-12-25/6-jackal-dock.patch`

No robot drives or lines up differently, and husky1 and mir1 never use it. In the 83 saved dock placings it would have acted
once (D-129).

The second H24 in Gazebo (`20261225-web-h24-2`) passed with this file, but did not need the fix: jackal1 stopped 0.12 to
0.22 m to the side. So the fix itself is checked only offline, with the real `place_on_conveyor` and a pretend robot: jackal1 at 0.37 m to the side, on
the floor before and on the belt now, 10 cm off the middle; at 0.16 and 0.20 m the same as before; husky1 at 0.26 m and mir1
at 0.23 m still in the middle. At 0.42 m jackal1 still cannot reach. The search takes about 25 s longer when it is needed.

## The second line-up for husky1 of 2026-12-25

In the third H10 run husky1 stopped 0.13 m to the side of C-104, just inside the 0.14 m where it does not line up. The arm
reaches C-104 only from about 0.12 m or less, with its old size and with the smaller one of edit 11. The two retries started from the same place.

| | Change | Turn off only this one |
|---|---|---|
| 13 | husky1 only, once per pick, and only after "no arm pose" from more than 0.08 m to the side: it moves along the rack again, to within 0.08 m, and plans again. The result has `line_up_closer_from_m` | set `LINE_UP_CLOSER = {}` |

Undo: `git apply -R docs/plans/undo-2026-12-25/10-husky-line-up.patch`

A pick that worked before never gets to this code. When it is used, it adds one or two moves along the rack.

Checked offline (`throwtest/lineup_all.sh`): the real `pick_shelf` up to the grip, with a pretend robot that slips and rolls as
in the H10 log. 52 starts with the old and the new file: C-104 from 0.13 and 0.139 m (6 starts) was refused and is gripped
now; the other 46, with all those of mir1 and jackal1, are the same.

In Gazebo, husky1 alone, without Nav2, starting 0.13 m to the side (`mirshelf/c104.sh`): the old file refused C-104 as in H10. The
new file picked it 3 of 3 times: it lined up once, to 0.01 to 0.02 m, pulled the box out and put it back. Neither the robot
nor the box tilted, and no other box moved. In the next
H10 run (`20261225-web-h10-3`) it was not needed.

## Tests of the shelf fix (2026-12-24)

One robot, without Nav2, picking a box and putting it back from several arrival poses:

| | Before | With the fix |
|---|---|---|
| mir1, right rack | 13 of 18 | 16 of 16, then 6 of 6 with the final file (within 5 cm along the rack) |
| jackal1 in a 2 m aisle, right rack | 0 of 3 | 6 of 6, then 2 of 2 with the final file (within 4 cm) |
| husky1 from the pose of the H05 accident | thrown in 1 of 2, on the wrong rack in the other | 4 of 4 on the right rack; 2 starts refused safely |

Whole fleet with Nav2 and the final file (`tests/runs/20261224-shelf-*`); no robot was thrown or tilted in any of them:

| Mission | Result |
|---|---|
| H05 | 2 of 3 completed (508 s, 531 s); the first stopped because no program could reach husky1's arm from the fleet's start |
| H12, H13, H22 | completed (767 s, 599 s, 565 s) |
| LH_TWO_STUCK without blocks | completed (385 s) |

`tests/run_robots.sh`: 19 passed, 0 failed. Backend suite: 710 passed, 1 old failure (a missing review folder).

mir1's boxes still turn by about 1 degree with each placing. The test of jackal1 in `tests/run_robots.sh` used D-036,
which is fixed in the world, so it could never be held; it uses D-129 now.
