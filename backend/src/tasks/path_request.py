"""The Nav2 path of a drive (the dispatcher's _compute_path, moved here for Part C): straight to the goal, or
through a detour's via points with Nav2's compute_path_through_poses, as one path that is reserved and followed
like any other.

A detour comes from a REROUTE (task params.detour, set by drive_progress.watched_drive), or from here: a straight
path that passes a saved blocked spot (stores/redis/blocked_spots.py) gets the shortest way round all of them
instead, with no supervisor call. No way round: the straight path, and the drive meets the spot as before.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import time
from types import SimpleNamespace

from stores.ros.path_watch import keep_while_free
from stores.ros.RosBridgeStore import build_goal_pose
from tasks.detour_path import detour_path, path_points
from tasks.detour_registry import detour_of, remember_path, set_detour
from tasks.saved_spot_ways import ways_round_saved_spots

logger = logging.getLogger(__name__)
CHECK_S = 15.0  # one Nav2 path request while an offer is checked


async def request_path(dispatcher, execution, target: str):
    bridge = dispatcher.rosbridge_client
    xy = bridge.node_xy(target)
    if xy is None:
        raise ValueError(f"Unknown navigation target {target}")
    left = execution.deadline - time.monotonic()
    goal = build_goal_pose(*xy, yaw=bridge._travel_heading(execution.robot_id, xy))
    detour = detour_of(execution)
    if detour is not None:
        return await _along(dispatcher, execution, detour, xy, goal, left)
    plan = await _path(bridge, execution, "compute_path_to_pose", {"goal": goal}, left)
    ways = await ways_round_saved_spots(dispatcher, execution, target, plan)
    if not ways and plan.success:
        remember_path(execution.robot_id, plan.values["path"])
    for detour in ways:  # the shortest first; the next one when Nav2's path along it is refused
        set_detour(execution, detour)
        if (plan := await _along(dispatcher, execution, detour, xy, goal, left)).success:
            break
    return plan


async def _along(dispatcher, execution, detour, xy, goal, left):
    ask = functools.partial(_path, dispatcher.rosbridge_client, execution, timeout=left)
    plan = await detour_path(ask, dispatcher.redis, detour["via"], xy, goal)
    if plan.success:
        keep_while_free(plan.values["path"])  # Nav2's fresh straight route is no reason to leave it
        remember_path(execution.robot_id, plan.values["path"])
        set_detour(
            execution, {**detour, "track": path_points(plan)}
        )  # progress along what it drives
    return plan


async def way_drivable(
    dispatcher, robot: str, target: str, via: list, spot: dict | None
) -> str | None:
    """None when Nav2 can drive ``robot`` along a detour's via points to ``target`` and off ``spot``; else why not."""
    bridge = dispatcher.rosbridge_client
    xy = bridge.node_xy(target)
    goal = build_goal_pose(*xy, yaw=bridge._travel_heading(robot, xy))
    run = SimpleNamespace(robot_id=robot, cancel_requested=asyncio.Event())
    ask = functools.partial(_path, bridge, run, timeout=CHECK_S)
    plan = await detour_path(ask, dispatcher.redis, via, xy, goal, (spot,) if spot else ())
    return None if plan.success else plan.values.get("error") or "Nav2 found no path along it"


async def _path(bridge, execution, name: str, args: dict, timeout: float):
    # ComputePathToPose, ComputePathThroughPoses
    kind = "".join(part.title() for part in name.split("_"))
    args = {"use_start": False, **args}  # a leg of a detour gives its own start
    return await bridge.path_action(
        execution.robot_id, name, kind, args, timeout, execution.cancel_requested
    )
