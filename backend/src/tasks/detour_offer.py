"""values.detours of a failed drive (Part C): the ways round the spot ahead of the robot, for a REROUTE.

Offered for a failed drive that did not time out, whose goal is not closed (route_losses: something stands on the
goal, no way round it reaches it) and that is not permanent. Every way avoids the spot ahead and all saved spots
(stores/redis/blocked_spots.py). The supervisor gets a summary of each way (label, length, extra metres, places
and zones it passes, the robots of values.seen near it); the via points stay in Redis (OFFER_KEY) for the REROUTE.
"""

from __future__ import annotations

import asyncio
import json
import logging
from uuid import uuid4

from stores.redis.blocked_spots import OFFER_KEY, OFFER_TTL_S, closed_lines
from stores.topo.detour_search import find_detours
from tasks.detour_registry import path_heading
from tasks.detour_summary import other_robots, robot_on_spot, summary
from tasks.path_request import way_drivable

logger = logging.getLogger(__name__)


async def add_detours(dispatcher, robot: str, task: dict, failure: dict) -> None:
    values = failure.get("values") or {}
    if task.get("primitive_type") != "NAVIGATE_TO" or failure.get("timed_out"):
        return
    if values.get("closed") or values.get("permanent"):
        return
    topo, target = dispatcher.topo_graph, task.get("target_node")
    poses = getattr(dispatcher.rosbridge_client, "poses", None) or {}
    pose = poses.get(robot)
    if pose is None or topo is None or target not in topo.ensure_loaded().nodes:
        return
    try:
        closed = await closed_lines(dispatcher.redis) | set(dispatcher.excluded_edges)
        heading = path_heading(robot, pose[0], pose[1])  # along its Nav2 path, not the map's lines
        args = (topo, pose[0], pose[1], target, closed, True, heading)
        found = await asyncio.to_thread(find_detours, *args)
        robots = other_robots(poses, robot, (values.get("seen") or {}).get("robots") or [])
        standing = robot_on_spot(robots, found.get("spot"))
        if standing:  # no way round a robot (west run 5: mir1 parked at its wait spot, on the way)
            found["spot"]["robot"] = standing["id"]
            found["ways"], found["why"] = (
                [],
                f"{standing['id']} stands on the spot ahead: a robot blocks, not a thing",
            )
        else:
            await _drivable_only(dispatcher, robot, target, found)
        offer = uuid4().hex
        kept = json.dumps({**found, "robot": robot, "target": target})
        await dispatcher.redis.redis.set(OFFER_KEY.format(offer), kept, ex=OFFER_TTL_S)
    except Exception:  # no detours: the supervisor decides without them
        logger.exception("No detours for %s to %s", robot, target)
        return
    detours = summary(found, offer, robots)
    tried = (task.get("params") or {}).get("detour")  # this drive was already a REROUTE
    if tried:
        detours["tried"] = {"label": tried.get("label"), "spot": tried.get("spot")}
    failure["values"] = {**values, "detours": detours}
    logger.info("Detours for %s to %s: %s", robot, target, failure["values"]["detours"])


async def _drivable_only(dispatcher, robot: str, target: str, found: dict) -> None:
    """Keep the ways Nav2 can drive: the map is coarser than the floor (H12 run 4, 2026-12-22: way A's path went back
    through the spot, and Sonnet chose it twice)."""
    kept, why = [], []
    for way in found["ways"]:
        error = await way_drivable(dispatcher, robot, target, way["via"], found.get("spot"))
        if error is None:
            kept.append(way)
        else:
            why.append(f"way {way['label']}: {error}")
    if why:
        logger.info("Detours of %s to %s not offered: %s", robot, target, why)
    if why and not kept:
        found["why"] = "Nav2 cannot drive any way round: " + "; ".join(why)
    found["ways"] = kept
