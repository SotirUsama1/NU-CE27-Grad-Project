"""Before a replan in Gazebo: book where the robots and the mission boxes really are.

The planner's booking (MockWorld) only follows the scripts' results. After an error or a STOP it can be wrong:
  * a failed drive is booked at its start, but the robot stands somewhere else (2026-12-19: mir1 stayed next to
    rack D1 after circling it, booked "home"; husky1 was then sent there and blocked)
  * a place cut off by STOP left box_d_006 on the floor, booked "held by mir1"; the next plan said "place" again
So run_gazebo_mission.py reads /gazebo/model_states once before each replan and corrects the booking:
  robot  -> the nearest named place (robots stand at places; box_ and rack_ places excluded)
  box    -> on its shelf   (near its shelf_box_ place, at its shelf height)
         -> on a conveyor  (near a conveyor_ place, belt height)
         -> held           (booked as held by a robot that is near it, and above the floor)
         -> on the floor   (centre at about half its height) at the nearest drop/station/dock/zone/home place
Every change is returned as a sentence; those go to the LLM as events ("resync from Gazebo: ...").
"""
from __future__ import annotations

import math

from .preflight import BOX_XY_TOL_M, BOX_Z_TOL_M, gz_name, parse_model_states

ECHO = 'timeout 20 ros2 topic echo --once --full-length /gazebo/model_states 2>/dev/null'
FLOOR_KINDS = ('drop', 'station', 'dock', 'zone', 'home')
HELD_NEAR_M = 1.6           # a held box is within this of its robot's centre
FLOOR_Z_SLACK_M = 0.04      # floor box: centre within half its height + this. Not 0.10: jackal1 carries box_a_117
                            # (0.30 m high) with its centre at 0.23 m, 8 cm above the floor (Gazebo 2026-12-20)
CONVEYOR_NEAR_M = 1.6
BELT_Z = (0.55, 1.05)       # centre height of a box on the belt (box_at z 0.78, Gazebo 2026-12-18)


def _nearest(xy, places: dict, ok) -> tuple[str | None, float]:
    best, d_best = None, math.inf
    for name, p in places.items():
        if not ok(name, p):
            continue
        d = math.dist(xy, (p['x'], p['y']))
        if d < d_best:
            best, d_best = name, d
    return best, d_best


def apply(models: dict, world, fleet, items: dict, robots: list[str]) -> list[str]:
    """Correct `world` from Gazebo poses. Returns the changes as sentences."""
    L = fleet.locations
    notes = []
    for r in robots:
        pose = models.get(r)
        if pose is None:
            continue
        place, d = _nearest(pose[:2], L, lambda n, p: not n.startswith(('box_', 'rack_')))
        if place and place != world.robot_place.get(r):
            notes.append(f'{r} stands at {place} ({d:.1f} m from it), not at {world.robot_place.get(r)}')
            world.robot_place[r] = place
    for name, b in items.items():
        pose = models.get(gz_name(name))
        if pose is None:
            continue
        xy, z = pose[:2], pose[2]
        h = (b.get('size_m') or [0, 0, 0.3])[2]
        shelf = L.get(b.get('pick_location') or '')
        holder = world.held_by.get(name)
        was = f'held by {holder}' if holder else f'at {world.item_at.get(name)}'
        if (shelf is not None and b.get('z_bottom_m') is not None and math.dist(xy, (shelf['x'], shelf['y'])) <=
                BOX_XY_TOL_M and abs(z - (b['z_bottom_m'] + h / 2)) <= BOX_Z_TOL_M):
            now, at, floor, held = 'on its shelf', b['pick_location'], False, None
        elif holder and models.get(holder) and math.dist(xy, models[holder][:2]) <= HELD_NEAR_M \
                and z > h / 2 + FLOOR_Z_SLACK_M:
            continue                                            # still in the gripper: booking is right
        else:
            belt, d_belt = _nearest(xy, L, lambda n, p: n.startswith('conveyor_') and 'lineup' not in n)
            if belt and d_belt <= CONVEYOR_NEAR_M and BELT_Z[0] <= z <= BELT_Z[1]:
                now, at, floor, held = f'on the conveyor at {belt}', belt, False, None
            elif z <= h / 2 + FLOOR_Z_SLACK_M:
                at, d = _nearest(xy, L, lambda n, p: p.get('kind') in FLOOR_KINDS and 'lineup' not in n)
                now, floor, held = f'on the floor {d:.1f} m from {at}', True, None
            else:
                continue                                        # somewhere we cannot name: keep the booking
        before = (world.held_by.get(name), world.item_at.get(name), name in world.item_on_floor)
        world.held_by[name], world.item_at[name] = held, at
        if floor:
            world.item_on_floor.add(name)
        else:
            world.item_on_floor.discard(name)
        if before != (held, at, floor):
            notes.append(f'{name} is {now} (was booked {was})')
    return notes


async def sync(runner, world, fleet, items: dict, robots: list[str]) -> list[str]:
    """Read Gazebo once and correct the booking. A failed read changes nothing."""
    import asyncio
    from .gazebo_robot import ROS_SETUP
    proc = await asyncio.create_subprocess_exec('docker', 'exec', runner.container, 'bash', '-c',
                                                f'{ROS_SETUP} && {ECHO}', stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.DEVNULL)
    out, _ = await proc.communicate()
    models = parse_model_states(out.decode(errors='replace'))
    if not models:
        return []
    return [f'resync from Gazebo: {n}' for n in apply(models, world, fleet, items, robots)]
