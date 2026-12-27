# Branch Comoruos-Testing

Peter's merge (`peter_dd6b88b_merge`, 287ccf7) with the LLM planner of `llm-hetro` (90cb763) added in `llm_planner/`.
World, robots, Nav2, `pick.py`, `backend/` and `web/` are exactly those of `peter_dd6b88b_merge`.

Not taken from `llm-hetro`: its changes to `pick.py`, `arm_pose.py`, `navigator.py`, `nav2_launch.py`, `waypoints.yaml`
and the `.world` file, and its note `S1_PICK_NOTES.md`.

## Changes to the planner, so that it fits this world

| # | Problem | Change |
|---|---|---|
| 1 | The box list was made from `llm-hetro`'s world. Here C-107 is fixed in place and C-104 is smaller | `config/boxes.json` made again with `tools/build_boxes.py`; only these two boxes changed |
| 2 | mir1's home was sent to `go_to.py` as `home_husky2`, a name this `waypoints.yaml` no longer has | `config/extra_places.json` is empty; `home_mir1` comes from `waypoints.yaml`. `tests/test_step9.py` follows |
| 3 | A scenario with C-107 would stop with "not on its shelf, restart Gazebo", which does not help here | `planner/preflight.py` says the box is fixed in place; one new test |
| 4 | Example commands asked for C-107 as if it could be moved | `tools/web/console.html`: now an example of a refused request |
| 5 | The start commands were for `llm-hetro`'s container | `README.md`: `Sim/gzScripts/runFleetBridge`, container `cyberscape-fleet`; `NOTES.md` one line |
| 6 | `--dry-run` failed every conveyor mission (in `llm-hetro` too): the pretend runner answered PLACED, not PLACED_ON_CONVEYOR | `planner/gazebo_robot.py`, `DryRunner` only |

Undo all six: `git revert` the commit "Fit the LLM planner to the world of peter_dd6b88b_merge". The commit before it is
the exact copy.

## Known

- S1H, S7B1 to S7B5 and `tools/run_scaling.py` use C-107: mock robots or LLM only, not Gazebo.
- The planner runs `pick.py` itself, not through `pick_bridge.py`, so it does not have that file's extras (driving out
  a robot that ends too near a rack after a pick).
