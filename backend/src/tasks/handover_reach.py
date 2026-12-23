"""Which of a handover's robots can drive the box on from the handover spot to the goal: Nav2 plans each one's
path from the spot, and a path that passes a saved blocked spot, or the spot ahead of the robot that failed (saved
only with the HANDOVER), counts only when the map has a way round them. H12 handover run 3 (2026-12-23): mir1 took
A-037 over and then had no path to the dock. A robot that cannot is not offered; with none left, no offer."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from stores.redis.blocked_spots import blocked_spots, offered_spot
from stores.ros.RosBridgeStore import build_goal_pose
from stores.topo.detour_search import find_detours
from tasks.detour_path import crossed
from tasks.path_request import CHECK_S, _path


async def reaching(
    dispatcher, robots: list[str], start: str, target: str, failure=None
) -> list[str]:
    redis = getattr(dispatcher, "redis", None)
    spots = await blocked_spots(redis) if redis is not None else []
    ahead = await offered_spot(redis, failure) if redis is not None and failure else None
    spots += [ahead[0]] if ahead else []
    return [r for r in robots if await can_deliver(dispatcher, r, start, target, spots)]


async def can_deliver(dispatcher, robot: str, start: str, target: str, spots=()) -> bool:
    bridge = dispatcher.rosbridge_client
    a = bridge.node_xy(start) if hasattr(bridge, "node_xy") else None
    b = bridge.node_xy(target) if hasattr(bridge, "node_xy") else None
    if a is None or b is None or not hasattr(bridge, "path_action"):
        return True  # nothing to check with: as before
    run = SimpleNamespace(robot_id=robot, cancel_requested=asyncio.Event())
    args = {"start": build_goal_pose(*a), "use_start": True}
    args["goal"] = build_goal_pose(*b, yaw=bridge._travel_heading(robot, b))
    plan = await _path(bridge, run, "compute_path_to_pose", args, CHECK_S)
    through = set(crossed(list(spots), plan)) if plan.success else set()
    if not plan.success or not through:
        return plan.success
    topo = getattr(dispatcher, "topo_graph", None)
    if topo is None:
        return False
    closed = {line for spot in spots for line in spot.get("lines", [])}  # round every one of them
    found = await asyncio.to_thread(find_detours, topo, *a, target, closed, False)
    return bool(found["ways"])  # request_path drives round them (saved_spot_ways.py)
