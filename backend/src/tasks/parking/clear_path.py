"""A route is not reserved through a robot that stands idle on it: that robot is asked to leave first (tasks/parking).
S10 of 2026-12-15: mir1 reserved its way to D-006 over the dock, where jackal1 stood after its check. Every drive of
jackal1, to wait_dock too, then crossed mir1's reservation and was refused, and all three robots stayed stuck."""

from __future__ import annotations

import logging
import math
import time

from stores.topo.path_reservations import CELL_M
from tasks.parking.spots import PARKED_M, wait_spots

logger = logging.getLogger(__name__)

ASKED_S = 5.0  # the robot in the way counts as asked this long after the last refused reservation
GIVE_UP_S = (
    30.0  # it did not leave (held for a human, no way out): the route is reserved all the same
)


def at_work(parker) -> set[str]:
    """The robots with a task or on their way to a wait spot."""
    runs = getattr(parker.d, "_executions", None) or {}
    return {run.robot_id for run in runs.values()} | set(parker.drives)


def in_the_way(parker, robot: str, keys) -> bool:
    """True while a robot with nothing to do stands on one of the cells ``keys`` would reserve. Robots at a wait
    spot stay where they are."""
    now, keys = time.monotonic(), set(keys)
    moving = at_work(parker)
    graph = parker.d.topo_graph.ensure_loaded()
    for other, pose in parker.poses().items():
        x, y = pose[:2]
        on_route = f"lock:cell:{math.floor(x / CELL_M)}:{math.floor(y / CELL_M)}" in keys
        parked = any(math.dist((x, y), s) <= PARKED_M for s in wait_spots(graph, other).values())
        if other == robot or other in moving or parked or not on_route:
            parker.blocked_since.pop((robot, other), None)
            continue
        since = parker.blocked_since.setdefault((robot, other), now)
        if now - since >= GIVE_UP_S:
            continue
        if since == now:
            logger.info("%s stands on the route of %s: asked to leave first", other, robot)
        parker.asked_until[other] = now + ASKED_S
        return True
    return False
