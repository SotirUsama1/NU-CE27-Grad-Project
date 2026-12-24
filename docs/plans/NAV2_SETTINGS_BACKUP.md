# Nav2 turning settings: the backup from before 24 Dec 2026

File: `Sim/ros_ws/src/warehouse_navigation/config/nav2_params.yaml`, section `controller_server` -> `FollowPath`.

On 24 Dec 2026 eight values were put back to what they were before Peter's commit `dd6b88b` (14 Dec). This page keeps
the settings from **before** that change ("Peter's values"), so we can return to them.

## The 8 values

| Setting | Peter's values (the backup) | Since 24 Dec | What it does |
|---|---|---|---|
| `vx_std` | **0.15** | 0.2 | how different the tried speeds are |
| `vy_std` | **0.1** | 0.2 | the same sideways (our robots cannot do it) |
| `wz_std` | **0.16** | 0.4 | how different the tried turns are; the main one |
| `wz_max` | **0.85** | 1.0 | fastest turn, rad/s |
| `PathAlignCritic: cost_weight` | **18.0** | 14.0 | stay on the route |
| `PathAngleCritic: cost_weight` | **4.0** | 2.0 | face along the route |
| `PathAngleCritic: max_angle_to_furthest` | **0.7** | 1.0 | how far off the route's direction is accepted, rad |
| `PreferForwardCritic: cost_weight` | **8.0** | 5.0 | drive forwards rather than backwards |

Everything else in the file is the same, also Peter's exact arrival (`xy_goal_tolerance` 0.20, `yaw_goal_tolerance` 0.12).

## How to go back

From the root of the project:

```bash
git apply -R docs/plans/nav2-turning-2026-12-24.patch
```

If that fails because the file was changed later, type the values of the "Peter's values" column in by hand, or copy
the section at the end of this page. Commit `32c017c` has the whole old file:
`git show 32c017c:Sim/ros_ws/src/warehouse_navigation/config/nav2_params.yaml`

Then start the simulation again: Nav2 reads the file only when it starts.

## Why Peter lowered them

His commit says: "MiR walks straighter (tighter Nav2 yaw, lower MPPI turn noise, slower creep without
yaw-while-rolling)". The note in the file: "smaller spread = less left/right hunting (esp. MiR casters)".

## Why they were put back

In H08 (`20261224-hard-watch-h08`) both robots got stuck or turned very slowly in sharp turns; mir1 turned left and
right on free floor for 1 min 47 s. Then one robot alone, no box, drove the same turns with each version:

| | Peter's values | Since 24 Dec |
|---|---|---|
| husky1, average drive | 37.6 s | 20.7 s |
| mir1, average drive | 20.2 s | 12.9 s |
| husky1, drives where it got stuck | 5 of 9 | 2 of 9 (3 and 6 cm from the goal) |
| mir1, drives where it got stuck | 0 of 9 | 0 of 9 |
| husky1 / mir1, closest to a rack | 14 / 53 cm | 38 / 60 cm |
| mir1 on a straight 8 m aisle, farthest off the line | 1.0 cm | 1.9 cm |
| husky1 on the same aisle | 14.0 cm | 4.1 cm |

The straight aisle is one drive per robot and version. mir1's long turning did not happen again in this test with
either version.

Then with boxes, all three robots: `tests/run_robots.sh` 19 passed, 0 failed (`20261224-221800-robots`), and H08 again:

| H08 | Peter's values (`hard-watch-h08`) | Since 24 Dec (`hard-turn-h08`) |
|---|---|---|
| Result | 3 of 4 boxes | 4 of 4 boxes |
| Time | 1335 s | 677 s |
| Failed drives that needed the LLM | 5 | 1 (mir1 stood in the way) |
| mir1, left/right swaps per metre | 0.29 | 0.17 |
| mir1, closest to a rack while driving | 17 cm | 34 cm |

The two H08 runs shared the boxes differently (mir1 carried 3 in the second), so not all of the time is the settings.

## When to go back

- mir1 swings left and right while driving straight
- the robots stop at a shelf less exactly, so picks or places fail more often
- a robot touches a rack while driving
- a held box is thrown or tilts in a turn (the robots turn faster now)

## The whole section with Peter's values

```yaml
    FollowPath:
      # MPPI (Model Predictive Path Integral): every cycle it samples batch_size possible motions for
      # the next time_steps x model_dt seconds, scores each one with the critics below (stay on the
      # route, keep the whole footprint clear of obstacles, head for the goal...) and drives the
      # weighted best. Unlike a pure path follower it steers around tight corners instead of stopping.
      plugin: "nav2_mppi_controller::MPPIController"
      time_steps: 28              # 28 x 0.1 s = 2.8 s ahead
      model_dt: 0.1               # s, same as 1 / controller_frequency
      batch_size: 1000            # motions tried per cycle
      vx_std: 0.15                # smaller spread = less left/right hunting (esp. MiR casters)
      vy_std: 0.1
      wz_std: 0.16
      vx_max: 0.8                 # m/s forward (wheel controller allows 1.0; 0.8 leaves margin in 1.6 m aisles)
      vx_min: -0.35               # m/s backward, for getting out of tight spots
      vy_max: 0.5                 # unused: the diff-drive model cannot move sideways
      wz_max: 0.85                # rad/s; slightly below wheel limit to cut zigzag
      iteration_count: 1
      prune_distance: 2.5         # m of route ahead that is considered (>= vx_max x 2.8 s look-ahead)
      transform_tolerance: 0.1
      temperature: 0.3
      gamma: 0.015
      motion_model: "DiffDrive"
      visualize: false
      reset_period: 1.0
      regenerate_noises: false
      critics: ["ConstraintCritic", "CostCritic", "GoalCritic", "GoalAngleCritic", "PathAlignCritic",
                "PathFollowCritic", "PathAngleCritic", "PreferForwardCritic", "VelocityDeadbandCritic"]

      # Respect the speed limits above
      ConstraintCritic:
        enabled: true
        cost_power: 1
        cost_weight: 4.0
      # Keep the whole footprint off obstacles and out of the high-cost zone next to them
      CostCritic:
        enabled: true
        cost_power: 1
        cost_weight: 3.81
        critical_cost: 300.0
        consider_footprint: true
        collision_cost: 1000000.0
        near_goal_distance: 1.0
        trajectory_point_step: 2
      # Near the goal: get there, then face the goal direction
      GoalCritic:
        enabled: true
        cost_power: 1
        cost_weight: 5.0
        threshold_to_consider: 1.4
      GoalAngleCritic:
        enabled: true
        cost_power: 1
        cost_weight: 3.0
        threshold_to_consider: 0.5
      # Away from the goal: stay on the route, move along it, face along it
      PathAlignCritic:
        enabled: true
        cost_power: 1
        cost_weight: 18.0
        max_path_occupancy_ratio: 0.05
        trajectory_point_step: 4
        threshold_to_consider: 0.5
        offset_from_furthest: 20
        use_path_orientations: false
      PathFollowCritic:
        enabled: true
        cost_power: 1
        cost_weight: 5.0
        offset_from_furthest: 5
        threshold_to_consider: 1.4
      PathAngleCritic:
        enabled: true
        cost_power: 1
        cost_weight: 4.0
        offset_from_furthest: 4
        threshold_to_consider: 0.5
        max_angle_to_furthest: 0.7
        mode: 0                   # 0 = prefer driving forwards along the route
      # Drive forwards unless reversing is clearly better
      PreferForwardCritic:
        enabled: true
        cost_power: 1
        cost_weight: 8.0
        threshold_to_consider: 0.5
      # Avoid very weak commands. Its cost is (deadband - |speed|) for speeds below the deadband, so it also
      # punishes driving exactly straight (turn 0): with a 0.15 rad/s turn deadband the robots zig-zagged
      # (0.48 rad/s mean turn command while cruising, 0.76 left/right swaps per m); with Nav2's 0.05 they
      # drive straight (0.23 rad/s, 0.17 per m) and arrive sooner. Turning on the spot slower than the
      # Husky can (about 0.15 rad/s) is left to the behaviors (min_rotational_vel 0.4 below).
      VelocityDeadbandCritic:
        enabled: true
        cost_power: 1
        cost_weight: 35.0
        deadband_velocities: [0.05, 0.05, 0.05]
```
