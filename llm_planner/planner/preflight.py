"""Check Gazebo before a mission starts (tools/run_gazebo_mission.py runs it; --skip-check turns it off).

Both broken Gazebo missions of 2026-12-12 started from a world that was not the one the planner assumed:
  * husky1 was launched twice: two EKFs published different poses, Nav2 saw it jump 21 cm, 10 times a second
  * the world was not restarted: box_D_006 still lay on the floor at the receiving dock, robots stood elsewhere
So, one `docker exec` reads three things and the mission only starts if all of them are right:
  ros2 node list                 each robot has exactly ONE */ekf_filter_node (two = launched twice)
  ros2 action list               each robot has /<robot>/navigate_to_pose (its navigation.launch.py runs)
  /gazebo/model_states (once)    each robot stands within ROBOT_TOL_M of its start place, and each mission
                                 box is near its pick place at its shelf height (not on the floor, not moved)
"""
from __future__ import annotations

import math
import re
from typing import Optional

import yaml

ROBOT_TOL_M = 1.0        # m from the start place (a robot creeps a little; 1 m is far more than that)
BOX_XY_TOL_M = 1.6       # m from its shelf_box_ place: the place is 0.9-1.4 m in front of the box
BOX_Z_TOL_M = 0.10       # m: a box on its shelf has its centre at shelf height + half its height
SEP = '=====PREFLIGHT====='
NUM = r'(-?[0-9.]+(?:e[-+]?[0-9]+)?)'
POINT_RE = re.compile(rf'position=geometry_msgs\.msg\.Point\(x={NUM}, y={NUM}, z={NUM}\)')

SCRIPT = (f'ros2 node list 2>/dev/null; echo {SEP}; ros2 action list 2>/dev/null; echo {SEP}; '
          'timeout 20 ros2 topic echo --once --full-length /gazebo/model_states 2>/dev/null')
# --full-length: without it ros2 topic echo cuts lists after 128 entries and ends them with '...' (2026-12-17:
# ~600 models, the robots are spawned last, so they were missing and the '...' crashed the first parser)


def gz_name(name: str) -> str:
    from .gazebo_robot import gazebo_box
    return gazebo_box(name)


def parse_model_states(text: str) -> dict[str, tuple[float, float, float]]:
    """`ros2 topic echo --once /gazebo/model_states` -> {model: (x, y, z)}."""
    doc = text.split('\n---')[0]
    try:
        msg = yaml.safe_load(doc) or {}
    except yaml.YAMLError:
        return {}
    if not isinstance(msg, dict):
        return {}
    names, poses = msg.get('name') or [], msg.get('pose') or []
    out = {}
    for n, p in zip(names, poses):
        if isinstance(p, str):
            # '...' where ros2 topic echo cut the list; reprs in some ROS 2 versions:
            # "geometry_msgs.msg.Pose(position=geometry_msgs.msg.Point(x=-1.5, y=2.0, z=0.13), orientation=...)"
            m = POINT_RE.search(p)
            if m:
                out[n] = tuple(float(v) for v in m.groups())
            continue
        pos = (p or {}).get('position') or {}
        out[n] = (float(pos.get('x', 0)), float(pos.get('y', 0)), float(pos.get('z', 0)))
    return out


def check(output: str, fleet, robots: list[str], states: dict, items: dict) -> list[str]:
    """Problems found in the SCRIPT's output. Empty list = ready."""
    parts = output.split(SEP)
    if len(parts) < 3:
        return ['could not read ROS from the container (is it running? `docker ps`)']
    nodes = [ln.strip() for ln in parts[0].splitlines() if ln.strip()]
    actions = {ln.strip() for ln in parts[1].splitlines() if ln.strip()}
    models = parse_model_states(parts[2])
    problems = []
    if not models:
        problems.append('no answer on /gazebo/model_states (is Gazebo running?)')
    for r in robots:
        ekf = [n for n in nodes if n.startswith(f'/{r}/') and n.endswith('ekf_filter_node')]
        if len(ekf) > 1:
            problems.append(f'{r} runs {len(ekf)} ekf_filter_nodes: it was launched twice. Stop all launches '
                            f'(Ctrl+C) and start each robot once')
        elif not ekf and nodes:
            problems.append(f'{r}: no ekf_filter_node (is its robot launch running?)')
        if f'/{r}/navigate_to_pose' not in actions:
            problems.append(f'{r}: no /{r}/navigate_to_pose (is its navigation.launch.py running?)')
        if models:
            start = states.get(r, {}).get('location')
            want = fleet.locations.get(start) if start else None
            have = models.get(r)
            if have is None:
                problems.append(f'{r} is not in Gazebo')
            elif want is not None:
                d = math.dist(have[:2], (want['x'], want['y']))
                if d > ROBOT_TOL_M:
                    problems.append(f'{r} stands {d:.1f} m from its start place {start} '
                                    f'(at {have[0]:.2f}, {have[1]:.2f}): restart the launches, never Reset World')
    for name, b in (items or {}).items():
        if not models:
            break
        have = models.get(gz_name(name))
        if have is None:
            problems.append(f'{name}: no Gazebo model {gz_name(name)}')
            continue
        if (fleet.items.get(name) or {}).get('fixed'):       # a scenario written for another world (S1H: C-107)
            problems.append(f'{name} is fixed in place in this world; no robot can pick it. Use another scenario')
            continue
        place = fleet.locations.get(b.get('pick_location') or '')
        if place is not None and b.get('z_bottom_m') is not None:
            d = math.dist(have[:2], (place['x'], place['y']))
            z_want = b['z_bottom_m'] + (b.get('size_m') or [0, 0, 0])[2] / 2
            if d > BOX_XY_TOL_M or abs(have[2] - z_want) > BOX_Z_TOL_M:
                problems.append(f'{name} is not on its shelf: at ({have[0]:.2f}, {have[1]:.2f}, z {have[2]:.2f}), '
                                f'expected near {b["pick_location"]} at z {z_want:.2f}. Restart Gazebo')
    return problems


async def run(runner, fleet, robots: list[str], states: dict, items: dict) -> tuple[list[str], Optional[str]]:
    """(problems, raw output). Uses the runner's container and ROS setup."""
    import asyncio
    from .gazebo_robot import ROS_SETUP
    proc = await asyncio.create_subprocess_exec('docker', 'exec', runner.container, 'bash', '-c',
                                                f'{ROS_SETUP} && {SCRIPT}', stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.PIPE)
    out, err = await proc.communicate()
    text = out.decode(errors='replace')
    if proc.returncode not in (0, 124) and SEP not in text:
        return [f'docker exec failed: {err.decode(errors="replace").strip()[-200:]}'], text
    try:
        return check(text, fleet, robots, states, items), text
    except Exception as e:                          # a format we have not seen: say so, do not crash
        return [f'could not read the check output ({type(e).__name__}: {e}); run with --skip-check and tell '
                f'the LLM side'], text
