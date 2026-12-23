"""The wait spot a robot a CLEAR_WAY named leaves for: of the nearest free ones, the one with the shortest Nav2 way
that keeps off the stuck robot's way. All are planned (no drive) before the robot moves.

H13 with two robots (2026-12-23): the nearest spot for mir1 was wait_south_west, and its way there ran down the one
lane husky1's route went along, so husky1's reservation held it (CorridorBusy) and mir1 never left. A spot is
skipped when it lies on the stuck robot's last Nav2 path, or when Nav2's path to it runs along that path or by the
stuck robot once out of where it stands. Of the rest the shortest drive wins (nearest in a line can be a long way
round the racks). None keeps off: the nearest, as before.
"""

from __future__ import annotations

import asyncio
import logging
import math

from stores.ros.RosBridgeStore import build_goal_pose
from tasks.detour_registry import path_of
from tasks.parking.spots import choose_spot, free_spots

logger = logging.getLogger(__name__)
TRIES = 4  # free spots planned, nearest first
SPOT_OFF_M = 1.5  # a spot this close to the stuck robot's path is on its way
PASS_M = 1.0  # a way to a spot this close to the stuck robot's path or to it runs along its way
LEAVE_M = 2.5  # within this of where the robot stands its way may cross the stuck robot's (it stands on it)
CHECK_S = 10.0


async def pick_spot(parker, graph, robot: str, queued: list[str], near: bool) -> str | None:
    poses, taken = parker.poses(), parker.taken(robot)
    spot = choose_spot(graph, robot, poses, queued, taken, near=near)
    clear_way_for = getattr(parker.d.db, "clear_way_for", None)
    stuck = (await clear_way_for()).get(robot) if near and clear_way_for else None
    if spot is None or stuck is None or stuck not in poses:
        return spot
    bridge, stuck_path = parker.d.rosbridge_client, path_of(stuck)
    kept = {}
    for name in free_spots(graph, robot, poses, taken)[:TRIES]:
        if (length := await off_the_way(bridge, robot, name, poses[stuck], stuck_path)) is not None:
            kept[name] = round(length, 1)
    if not kept:
        return spot
    best = min(kept, key=kept.get)
    logger.info("%s leaves %s's way: %s, the shortest drive of %s", robot, stuck, best, kept)
    return best


async def off_the_way(bridge, robot: str, spot: str, stuck_pose, stuck_path: list) -> float | None:
    """The length of Nav2's way to ``spot`` when it keeps off the stuck robot's way, else None."""
    xy = bridge.node_xy(spot)
    if (
        xy is None
        or _near(xy, stuck_path, SPOT_OFF_M)
        or math.dist(xy, stuck_pose[:2]) < SPOT_OFF_M
    ):
        return None
    args = {"goal": build_goal_pose(*xy, yaw=0.0), "use_start": False}
    plan = await bridge.path_action(
        robot, "compute_path_to_pose", "ComputePathToPose", args, CHECK_S, asyncio.Event()
    )
    if not plan.success:
        return None
    start = bridge.poses[robot][:2]
    points = [
        (p["pose"]["position"]["x"], p["pose"]["position"]["y"])
        for p in plan.values["path"]["poses"]
    ]
    if any(
        math.dist(p, start) > LEAVE_M
        and (math.dist(p, stuck_pose[:2]) < PASS_M or _near(p, stuck_path, PASS_M))
        for p in points
    ):
        return None
    return sum(math.dist(a, b) for a, b in zip([start, *points], points, strict=False))


def _near(xy, path: list, radius: float) -> bool:
    return any(math.dist(xy, point) < radius for point in path)
