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
