# T023 in Gazebo (headless), 2026-12-11

Cases L_S1_1, L_EASY_SEQUENTIAL, L_S6_1 (benchmarks/scenarios/gazebo_l.py: the dev cases, husky1 held in
MAINTENANCE), planners M0_PLUS (control: a right plan every time) and LLM_COMPACT, real PICK / PLACE
(ROBOT_CARGO=1, pick_bridge.py), a fresh fleet per run (`tests/run_gazebo_l.sh`).

## Why the first two tries failed (nothing in the robots or the Sim was broken)

Try 1 (11:14, tests/runs/gazebo-l-try1-box-xy) and try 2 (11:24, tests/runs/gazebo-l-try2-husky1-blocks):

1. **husky1 blocked the aisle.** `run_robots.sh`'s smoke stage drives every robot 0.9 m east; husky1 stops at
   (-0.6, 2.0). In these cases husky1 is in MAINTENANCE, so it never moves again, and (-0.6, 2.0) is on the aisle
   the cases use (A-009 at y -1.6, A-037 at y 2.3, north to the dock). Nav2 on husky2 then found no path to
   box_a_037 (-0.49, 2.30): 84 "failed to generate a valid path" in try 1. In `run_robots.sh`'s own cases husky2
   picks A-004 far from there, and husky1 is working, so this never showed before.
   Checked on a fresh fleet (12:05): husky1 `go_to.py jackal_drop_2` (-4.84, 8.95) SUCCEEDED (14.6 m), then husky2
   `go_to.py shelf_box_a_037` and `box_a_037` both SUCCEEDED; then one request through the bridge
   (`/pick_request` husky2 box_a_037 pick) answered STARTED, then CARRYING: a real pick.
   Fix (test set-up only): `run_gazebo_l.sh` parks husky1 at jackal_drop_2 after the smoke stage.
2. **A wrong first diagnosis, reverted.** I first took the box node's coordinates for a point inside the rack and
   sent a NAV to a box node to its aisle point (`RosBridgeStore.node_xy`). Wrong: box nodes are navigation places
   (waypoints.yaml, clearance 0.95 m; the C5 Gazebo pilot reached box_a_037), and the aisle point failed the same
   way. Reverted, its test removed.
3. **The script's own bug.** The fleet container is started with `--rm`; `docker stop` returns before it is
   removed, so the next case's `run_robots.sh` found the name taken ("a container named cyberscape-fleet already
   exists") and every LLM_COMPACT run of try 2 never started. Fix: `fleet_down` waits until the container is gone.

Resources were not the cause: RAM 6 GB free, the smoke stage passed every time; / has under 1 GB free (watched).

## Results (try 3, 12:10–12:58; evidence in gazebo-l/: results, fleet start-up, fleet-logs.tar.gz)

| case | planner | plan right (first answer) | run | robots | what happened |
|---|---|---|---|---|---|
| L_S1_1 (A-037 to the dock) | M0+ | yes | **COMPLETED** | husky2 | real pick 2.5 min, carry 4 min, put down 42 s |
| L_S1_1 | LLM compact | yes (12 s) | **COMPLETED** | husky2 | same |
| L_EASY_SEQUENTIAL (inspect A-009, then A-037 to the dock) | M0+ | yes | ESCALATED | – | jackal1 "Failed to make progress" three times near (-0.9, 1.3) on the way to A-009; the backend gave up |
| L_EASY_SEQUENTIAL | LLM compact | yes (12 s) | **COMPLETED** | jackal1, husky2 | jackal1 passed the same place; inspection, pick, dock |
| L_S6_1 (A-037 and D-006 swap places) | M0+ | yes | ESCALATED | husky2 | see below |
| L_S6_1 | LLM compact | no (3 tries) | REJECTED | – | the plan moved D-006 wrongly (same error as in F6, sim_mock); the validator rejected it 3 times; no robot moved |

LLM: 2 of 3 runs right; M0+ (control): 1 of 3. First-call latency in Gazebo 12 s (5 s in sim_mock: Gazebo and the
model share the machine).

## Reading: model or system?

- **S1: works end to end.** First missions with a real PICK and put-down driven by the backend, for both planners.
- **EASY_SEQUENTIAL, M0+: the robot, not the plan.** The plan was right; jackal1 stalled on the aisle and the
  backend's NAV (three follow_path tries, none of go_to.py's unstick moves) gave up. The LLM run passed the same
  place a few minutes later: an intermittent navigation failure.
- **S6, M0+: the system.** A-037 and D-006 can be carried by a husky only (jackal1: shelf level out of reach), and
  husky1 is out, so husky2 had to do both. The dispatcher let husky2 drive to both boxes, pick A-037 (CARRYING), then
  start the pick of D-006 while holding A-037; that pick failed. Two gaps: (1) the dispatcher lets a robot that
  holds a box start another box's pick (sim_mock never shows it: carrying is not physical there); (2) nothing
  checks that a swap needs two carriers or a spare place while only one carrier works. Expected before the run.
- **S6, LLM: the model.** The same wrong plan as in sim_mock (F6): a limit of the 7B model on S6, caught by the
  validator, so nothing unsafe reached the robots.

## Not done

Repetitions (one run per case and planner); S6 with husky1 working; a fix for the two S6 gaps (a dispatcher
change, out of this phase's scope: spec "Out of scope", the dispatcher's robot choice).
