"""Ends when the reserved route a robot drives is blocked, so it stops and plans again.

Nav2 is asked for a fresh route once a second. A fresh route that leaves the reserved corridor is no reason to stop by
itself: the reserved one may still be free. In 4 of 5 S10 runs of 2026-12-15 jackal1 lost its route that way near
(7, 20), and mir1, waiting for the same aisle, took it within a second. So with NAV_KEEP_FREE_ROUTE Nav2's
is_path_valid then decides."""

from __future__ import annotations

import asyncio
import logging

from helpers.config import get_settings
from stores.topo.path_reservations import path_cells

logger = logging.getLogger(__name__)

LOOK_S = 1.0  # between two looks at the route
CORRIDOR_M = 0.35  # a fresh route this close to the reserved one is the same route


async def watch_path(bridge, namespace: str, path: dict) -> None:
    """Probe Nav2 without commanding any motion; only the originally leased path is sent to the controller."""
    corridor = await asyncio.to_thread(path_cells, path, CORRIDOR_M)
    goal = {**path["poses"][-1], "header": {"frame_id": "map"}}
    kept = False
    while True:
        await asyncio.sleep(LOOK_S)
        plan = await bridge.path_action(
            namespace,
            "compute_path_to_pose",
            "ComputePathToPose",
            {"goal": goal, "use_start": False},
            10,
            asyncio.Event(),
        )
        if plan.success:
            proposed = await asyncio.to_thread(path_cells, plan.values["path"], 0)
            if proposed.issubset(corridor):
                kept = False
                continue
        if not get_settings().NAV_KEEP_FREE_ROUTE or not await still_free(bridge, namespace, path):
            return
        if not kept:
            logger.info(
                "%s keeps its reserved route: Nav2 has another one, this one is free", namespace
            )
        kept = True


async def still_free(bridge, namespace: str, path: dict) -> bool:
    """Nav2's costmap has nothing on the route from the robot to its end. No answer counts as blocked."""
    try:
        answer = await bridge._call_service(f"/{namespace}/is_path_valid", {"path": path})
    except Exception as exc:  # noqa: BLE001 - refused, slow or disconnected: stop and plan again, as before
        logger.warning("%s: could not check its route: %r", namespace, exc)
        return False
    return answer.get("is_valid") is True
