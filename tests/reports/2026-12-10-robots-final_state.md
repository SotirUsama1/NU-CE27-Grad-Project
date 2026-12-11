# Robot test report: `final_state` in Gazebo (10 Dec 2026)

**Result: 16 of 17 checks passed, 1 failed.** The merged branch builds and runs: the fleet starts, the backend's
path to the robots works, and husky2 and jackal1 finished the full pick → carry → put mission. husky1 picked its
box but could not drive while carrying it. This is the one major finding: husky1 has now failed every carry
today (3 of 3), on three different routes.

Run folder: `tests/runs/20261210-224319-robots/` (logs, `summary.txt`, `summary.json`).
Command: `bash tests/run_robots.sh` (headless).

## 1. What was tested

| | |
|---|---|
| Code | branch `final_state`, commit `18bc8d6` (devvv2 + devvv merged, no local changes) |
| Image | `cyberscape/ros-humble:bridge` = `sotirusama/gzclassic:devvv` + rosbridge (built locally, not the pinned ID) |
| Fleet | Mahmoud's `multi_robot.launch.py`: husky1 (UR10e), husky2 (UR5e), jackal1 (UR3e), rosbridge on port 9090, one heartbeat node per robot |
| Mode | headless (no Gazebo window), own DDS domain (`ROS_DOMAIN_ID=42`) |
| Machine | Legion 5 laptop, RTX 3060 6 GB, 14 GB RAM |
| Duration | about 15 minutes (22:43 to 22:58) |

The suite runs four stages in order; each must pass before the next starts:

1. **build**: the ROS workspace of this checkout builds, and the fleet starts with rosbridge.
2. **ready**: Nav2 is active on every robot.
3. **smoke**: Mahmoud's `smoke_mixed_fleet.py`, through rosbridge (the same path the backend uses): right arm on each robot, controllers active, arms folded, then one short Nav2 drive per robot at the same time.
4. **cases**: all three robots at once, each in its own zone, easy boxes only. Every robot is fixed in the script; no planner or LLM is involved.

| Robot | Pick | Carry to | Put |
|---|---|---|---|
| husky1 | `box_A_134`, shelf level 2, aisle A5 | `packing_station_1` | onto shelf at `shelf_box_a_129` (level 2) |
| husky2 | `box_A_004`, shelf level 2, rack A1 | `zone_a` | onto shelf at `shelf_box_a_002` (level 2) |
| jackal1 | `box_D_036`, shelf level 1, rack D2 | `zone_d` | on the floor |

## 2. Results

### Stages 1 to 3: all passed

| Stage | Result |
|---|---|
| build | ✅ 5 packages built in 32 s; rosbridge up after 41 s |
| ready | ✅ Nav2 active on husky1, husky2, jackal1 within about 35 s |
| smoke | ✅ arms ur10e / ur5e / ur3e as expected; controllers active; arms folded (0.000 rad off); Nav2 status 4 (succeeded) for all three; drove 0.70 / 0.75 / 0.64 m; goal errors 0.20 / 0.15 / 0.26 m |

This closes stage 2 of the merge plan: the merged code builds, Mahmoud's fleet launch works with your packages,
and backend → rosbridge → Nav2 works on this laptop.

### Stage 4: robot cases

Times are simulated seconds unless marked real.

| Robot | Drive to shelf | Pick | Carry | Drive to put place | Put |
|---|---|---|---|---|---|
| husky1 | ✅ 39.9 s (stopped 0.39 m off: "close enough") | ✅ CARRYING (135 s sim, 462 s real) | ❌ **ABORTED**: 3 attempts, 28 recoveries, 2 unsticks, ended 2.45 m short, 0 collisions | not run | not run |
| husky2 | ✅ 37.3 s (0.35 m off) | ✅ CARRYING (144 s sim, 482 s real) | ✅ 25.9 s | ✅ 25.4 s | ✅ **PLACED** on the shelf (93 s real) |
| jackal1 | ✅ 69.4 s | ✅ CARRYING behind (64 s sim, 178 s real) | ✅ 10.3 s | (same place) | ✅ **PLACED** on the floor (92 s real) |

No robot touched anything: 0 collisions in every drive.

## 3. What the logs show

| Message | Count | What it means | Effect |
|---|---|---|---|
| `Optimizer fail to compute path` (controller_server) | husky1: **60**, husky2: 0, jackal1: 0 | Nav2's path follower (MPPI) found no safe way to follow the path | husky1's carry failure |
| `Collision Ahead - Exiting DriveOnHeading` / `backup failed` | husky1: **8**, others: 0 | Nav2 refused to back up because it saw an obstacle behind | part of the same failure |
| `robot is pinned or too close to a wall` (your navigator) | husky1: **2** | your navigator's escape move ran twice | it freed the robot, but Nav2 failed again afterwards |
| `Control loop missed its desired rate of 20 Hz` | jackal1: 502, husky1: 119, husky2: 3 | the laptop could not run the path follower 20 times per second (three robots + Gazebo on one CPU) | no failure by itself; makes tight spots harder |
| `Parameter 'hold_joints' has already been declared` | 3 | known message when several robots share one Gazebo | none |
| `Failed to get result for follow_path in node halt` | 2 (husky1) | Nav2 cancelling a path during a recovery | none |
| crashes, tracebacks, dead processes | **0** | | |

## 4. Major issue: husky1 cannot carry

**Symptom.** Every husky1 carry failed today, each time with the same log pattern (MPPI "Optimizer fail", backup
refused, the navigator's "pinned" escape, then Nav2 gives up). The robot never touched anything.

| When | Route | Result |
|---|---|---|
| afternoon, GUI run | rack D5 → `home_husky2` | ABORTED, stuck at the west end of the D5 aisle |
| afternoon, GUI run | → `shelf_box_d_125` | ABORTED, 1.0 m short |
| this run | aisle A5 → `packing_station_1` (open area, 2.44 m clearance) | ABORTED, 2.45 m short |

Over the same day husky2 carried 3 times and jackal1 2 times without a single failure. Before the carry, husky1
drove normally (this run: to its shelf in 39.9 s, no recoveries; the smoke drive passed).

**What this tells us.** The problem is husky1 *while carrying*, not one corner of the warehouse: the third failure
happened on a different route, towards an open station. Both Huskies carry the box the same way ("over" the
robot), so the box itself is not the obvious difference. What differs is the arm: husky1 has the large UR10e.

**Likely causes (not yet proven).**
1. While carrying, the UR10e or the box is marked as an obstacle around husky1 in its own costmap, so Nav2 sees
   itself as boxed in. On 6 Dec a similar effect ("phantom arm marks" behind husky2) blocked backing out after a
   pick, and was fixed by clearing the costmaps.
2. The heavier arm + box changes how husky1 turns, so MPPI cannot follow tight curves.

**How to confirm (about 1 to 3 hours).** Rerun only husky1: pick, then carry, with the local costmap and the
footprint recorded while it is stuck (RViz screenshot or a costmap dump). If cause 1, clear the costmaps after the
pick and keep the arm out of the lidar's view; if cause 2, tune the carry speed and turn limits for husky1.

**Why it matters for the LLM work.** If the planner chooses husky1 for a delivery, the mission will fail at the
carry step. Until it is fixed, husky1 is only reliable for drives and picks.

## 5. Risks and mitigations

| Risk | Likelihood / impact | Mitigation |
|---|---|---|
| husky1 carries fail (section 4) | high / high: blocks any mission that gives husky1 a delivery | Fix before the end-to-end LLM tests. Meanwhile give carry missions to husky2 / jackal1 in tests, and keep the husky1 case in the suite so the fix is measured |
| Laptop too slow (control loop misses, picks 3 to 8 real minutes with three robots) | high / medium: tight spots fail more, runs are long | Run headless (the suite's default); keep other apps closed; run the suite on a stronger machine (Mahmoud's) for final results |
| Nav2 stops 0.24 to 0.40 m short of shelf places | certain / low: picks still work, but take longer (line-up moves) | Already handled by `pick.py`'s line-up; tighter Nav2 tolerance at shelf places would save 40 to 90 s per pick |
| `go_to.py` exits with 0 even when Nav2 gives up | certain / medium: scripts continue as if the trip worked (this afternoon husky1 tried to place after an aborted drive) | The suite checks each step's status. The backend reports Nav2 results itself, so it is not affected. A one-line fix in `go_to.py` (exit 1 on failure) would protect other scripts |
| Image is a local rebuild, not Mahmoud's pinned one | low / low: same layers + rosbridge 2.0.8 | Results are comparable; confirm once on Mahmoud's machine |
| Disk nearly full (2.1 GB free on Linux) | medium / high: a full disk can corrupt files (happened on 7 Dec) | Run folders and builds live on `/mnt/docker-extra`; check `df -h /` before long runs |
| Gazebo killed for lack of RAM (happened on 7 Dec) | low to medium / medium | Headless runs; close the browser; swap is 2 GB (4 GB would add margin) |

## 6. What is not covered yet

- **LLM planning**: no model is used in these tests. Next suite part: C5 planning with Ollama (no Gazebo).
- **Backend executing pick/place**: the backend's load/unload steps still only wait (stage 3 of the merge plan).
- **Shelf places in the backend's map** (stage 4).
- **Repeatability**: one run per case. Two or three runs would separate real failures from one-off ones.

## 7. Suite notes

- The suite caught the husky1 failure and skipped its remaining steps, as designed.
- The console shows each stage's line as it finishes, then the whole summary again at the end; the exit code is 1
  when any check fails.
