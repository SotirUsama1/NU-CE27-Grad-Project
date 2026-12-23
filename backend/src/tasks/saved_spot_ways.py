"""The ways round the saved blocked spots a straight path crosses (Part C), shortest first, for request_path to try
in turn. H12 handover run 4 (2026-12-23): only the shortest was tried; Nav2's path along it still passed the spot, so
mir1's drive failed before it moved, although way B (83.3 m) went round it."""

from __future__ import annotations

import asyncio
import logging

from stores.redis.blocked_spots import blocked_spots, closed_lines
from stores.topo.detour_search import find_detours
from tasks.detour_path import crossed

logger = logging.getLogger(__name__)


async def ways_round_saved_spots(dispatcher, execution, target: str, plan) -> list[dict]:
    if not plan.success or dispatcher.redis is None:
        return []
    through = crossed(await blocked_spots(dispatcher.redis), plan)
    pose = (getattr(dispatcher.rosbridge_client, "poses", None) or {}).get(execution.robot_id)
    if not through or pose is None:
        return []
    closed = await closed_lines(dispatcher.redis)
    topo = dispatcher.topo_graph
    found = await asyncio.to_thread(find_detours, topo, *pose[:2], target, closed, False)
    robot = execution.robot_id
    if not found["ways"]:
        logger.warning("%s's path to %s crosses %s, no way round", robot, target, through)
        return []
    lengths = [way["length_m"] for way in found["ways"]]
    logger.info("%s's path to %s crosses %s: round it, %s m", robot, target, through, lengths)
    spot = ",".join(through)
    return [
        {"label": "auto", "via": way["via"], "robot": robot, "spot": spot} for way in found["ways"]
    ]
