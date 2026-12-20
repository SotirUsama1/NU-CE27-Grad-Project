# S1 execution failures: notes (branch pick-floor-robust, off 056f2da, not committed)

For whoever works on pick.py / go_to.py next. Times are sim time unless marked wall clock.

## The two reported points
| Claim | Verdict | Evidence |
|---|---|---|
| "No place on the floor" comes from the arrival heading or the room around the robot | Refuted | The search works only in the robot's own frame; it never looks at the world or the heading. Joints and grip were the same before and after a 36 m carry. |
| Its real cause | Found | The box does not sit perfectly straight on the cups. The box model was a straight box big enough to hold the turned one. Caught live in mission 7 (box turned 3.2 degrees): every spot 6 cm from the robot broke the 5 cm box-to-robot rule on the way down. Offline, the same model also put the starting pose 1-3 mm inside the 5 cm box-to-arm rule, which refuses every swing. |
| A floor pick fails when the robot is not right next to the box | Confirmed | pick.py only drove along its own axis, and only for a box within 0.8 m. In the last S1 log, though, mir1 was also lying on its side. Why it tipped is not known. |

## Other causes found while iterating
* After a place, folding the arm swept the plate 6-9 cm through the box. The box ended tilted 20 degrees and was still reported PLACED, because it was judged before the fold.
* Released robots drift. pick.py and arm_pose.py released the brake at the end: mir1 left its start by more than 1 m before the mission, and circled after a failed pick.
* The MiR rolls by itself when its arm is not in the travel pose. Uncommanded motion in 1.5 s: travel pose 0.03 m, folded back 0.00, folded forward -0.27, folded to the side -1.57. At the rack it rolled into a post and wedged (STUCK; only a fresh world frees it).
* MiR floor pick: it lifted the box, searched 187 s (wall clock) for a carry pose over itself that cannot exist, and put it back.
* pick.py crashed without a JSON line when robot_state_publisher did not answer in 20 s.

## Changes
pick.py
1. Held box from a shelf: true corners as it sits on the cups, for both the robot and the arm check. Limits unchanged (5 cm).
2. Place: each side is tried at 6, 12 and 20 cm from the robot.
3. Place: back off, rise, fold on a path checked against the standing box; the box is judged last.
4. Floor pick: drives up to a box within 3 m itself (Nav2 spin / backup / drive_on_heading). Otherwise NOT_REACHABLE, saying where to stand.
5. MiR: arm in the travel pose while it moves at the rack, folded only when braked; gap first, then sideways. More carry poses behind it.
6. Always ends parked (drive commands still move it). robot_description is asked up to 4 times.

arm_pose.py: ends parked instead of released.

## Where to stand for a floor pick
Rear to the box, box at most 0.20 m off the centre line. Rear-to-box gap: husky1 0.10-0.60 m, mir1 0.20-0.40 m, best 0.30 m.

## Tried and dropped
* Letting a swing start nearer than 5 cm to the arm: removed again, it loosened a collision rule, and the true box shape fixes nearly all of those cases.
* Holding the MiR in place while it turns, and carrying its floor box higher: neither worked.

## Missions (unmodified llm-hetro planner, each on a fresh world)
| Run | Result |
|---|---|
| 1 | FAILED: pick.py crash, mir1 STUCK at the rack, planner STOP during husky1's place |
| 2 | COMPLETED, 434 s wall clock (mir1 was first driven back to its start by hand) |
| 3, 4 | Not started: robots had drifted from their starts (fixed in arm_pose.py) |
| 5, 6 | Not started: start check got no answer on /gazebo/model_states, which was readable moments later |
| 7 | FAILED: husky1 "no place on the floor" (box model, fixed after this run) |
| 8 | COMPLETED, 364 s, 0 replans, both boxes upright |
| 9 | COMPLETED, 391 s, 0 replans, both boxes upright |
| 10 | Not started: start check did not see /mir1/navigate_to_pose, though Nav2 was active |
| 11 | COMPLETED, 398 s, 0 replans, both boxes upright (same untouched world as 10) |

Runs 8 onwards use the final code.

## Other tests with the final code
* husky1's real failing grip from mission 7: placed, box upright.
* Floor picks: husky1 4 of 4 (where the mission left it, beside, in front, about 2.4 m away), mir1 4 of 4. Nav2 refused two of mir1's moves to its test starts, so mir1 was not tested from in front or 2 m away with the final code (it passed those before the last edits).
* Fold planned clear of the box at 10 of 10 shelf offsets (offline).

## Known limits
* A grip pressed in 10 mm and tilted 1.1 degrees still finds no place: it starts 0.7 mm inside the 5 cm arm rule (offline).
* Shelf picks by mir1 can still be refused for being more than 0.30 m to the side; it is then NOT_REACHABLE and must drive to the shelf place again. Seen in repeat tests with earlier versions, not in missions 7-11.
* Top-gripped box: if no checked fold path is found, the arm still folds the old way and the result has a fold_note.

## Planner side (not changed)
* STOP was sent to husky1 in the middle of its place because mir1's independent plan failed. The box was already down but stayed booked as held, so later places failed.
* The same failed place is sent again unchanged (mission 7).
* After a NO_RESULT the failed step was shown as IN_PROGRESS and given `resume`: the event is handled before the step is marked INTERRUPTED.
* `go_to.py home_mir1` is sent, but waypoints.yaml has no such place (only the planner's extra_places.json).
* The start check reads the action list and /gazebo/model_states once; on a busy machine it refuses good worlds (missions 5, 6, 10). Asking two or three times would do.

# 2026-12-20: combined test with the LLM side's fixes (llm-hetro 8655e8c), S1 and S2

## Runs (each on a fresh world)
| Run | pick.py | Result |
|---|---|---|
| S1 run 1 | f5684e1 | COMPLETED, 385 s, 0 replans |
| S1 run 2 | f5684e1 | COMPLETED, 398 s, 0 replans |
| S2 try 1 | f5684e1 | FAILED, 504 s, 1 replan: belt out of reach, then the arm could not fold |
| S2 try 2 | half-done fix | FAILED, 358 s, 1 replan: a mistake in that fix (side_name used before it was set) |
| S2 run 1 | final | COMPLETED, 576 s, 0 replans |
| S2 run 2 | final | COMPLETED, 377 s, 0 replans |
| S1 regression | final | COMPLETED, 378 s, 0 replans |

## Causes found in S2 (jackal1, box_A_117 onto the belt) and what changed in pick.py
1. Belt out of reach. go_to.py no longer checks the heading, so jackal1 arrives turned about 90 degrees, turns on the
   spot at the belt and slides 0.25-0.33 m sideways. The UR3e reaches the belt up to 0.30 m off (offline map); it stood
   0.32 m off. Now: if more than 0.15 m off, it drives out at an angle and lines up again (up to 3 times).
2. Nav2 refuses that drive, and the drive away afterwards ("Collision Ahead" on free floor: the lidar sees the carried
   box on the edge of the robot's outline; clearing the costmaps does not help). Nav2 is still asked first. If it
   refuses: at most 0.25 m at a time, each step only after a new lidar scan shows the strip ahead free.
3. Falling back to the floor, it put the box 8 cm beside itself: the plate was wedged between robot and box and the arm
   stayed out. Now a floor spot only counts if the arm can let go, back off and fold there.
4. No JSON line (NO_RESULT): robot_state_publisher stopped answering for good while still running. Now pick.py reads the
   description from the parameter file that process was started with. Every failure at start-up also gives a JSON line.
   Why the publisher stops is not known.

## Fixed: jackal1 stood still about 70 s on its first trip
On the way from home to shelf_box_a_117, at about (-0.07, -1.0), Nav2 asked for a turn on the spot at 0.34 rad/s. The
Jackal's wheels only drag at that speed: on the spot it stands still below about 0.55 rad/s, and turns at 0.45 when asked
for 0.8. Now the Jackal alone gets wider turn rates (TURNING in warehouse_nav/nav2_launch.py: wz_std 0.4, wz_max 1.5);
nav2_params.yaml is unchanged, and the settings made for husky and mir are identical to before.
* Home to shelf_box_a_117, fresh world each: before 105, 129, 111 s with 3, 4, 3 recoveries; after 44, 43, 43 s with none.
* S2 with it: COMPLETED, 445 s, 0 replans, no recoveries. jackal1 stopped 0.38 m from its goal at the belt, 0.48 m off
  the belt line, and lined up twice.
* The box tips over at the far end of the belt, against the stop. It does so without any robot too.

## Planner side (not changed)
* gazebo_sync.py books a box jackal1 still holds as "on the floor" (S2 try 2: box at z 0.23, 0.7 m from the robot, still
  on the gripper). The floor limit is half the box height + 0.10 m = 0.25 m; the Jackal carries its box 0.08 m up.
* After one failed place, the only robot online is refused that place, so the plan is "infeasible" and the mission ends
  with no second try (S2 tries 1 and 2).
* pick.py --on-conveyor that cannot reach the belt puts the box on the floor and reports PLACED with a
  `conveyor_fallback` field. gazebo_robot.py counts that as delivered onto the belt. Not seen in a run; from the code.
