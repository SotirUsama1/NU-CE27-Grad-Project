"""A drive whose goal has another robot standing on it waits for that robot to leave instead of failing
(docs/plans/PLAN.md, group 3; S10: husky1 failed three drives to a dock jackal1 and mir1 stood at)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import time

from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from tasks.parking.clear_path import at_work
from tasks.parking.closer import come_closer, stop_closer
from tasks.parking.costmaps import clear_costmaps
from tasks.parking.spots import CLEARED_M, SPOT_WAIT_S, holder

logger = logging.getLogger(__name__)


async def wait_for_goal(parker, execution, target: str) -> NavigationResult | None:
    """None once no other robot stands within HOLD_M of the goal; a failure, with the reason, once a robot with
    nothing to do has held it for SPOT_WAIT_S. One that works there (S10c: mir1 unloading on the dock, 124 s) is
    waited for until the drive's own deadline, unless it waits for a goal itself.
    While it waits, ``parker.wanted`` names the robot on the goal, so an idle one leaves at once, and it drives to a
    wait spot near the goal (closer.py)."""
    bridge, robot = parker.d.rosbridge_client, execution.robot_id
    if robot in parker.closer:
        return None  # this is that drive to the wait spot
    xy = bridge.node_xy(target) if hasattr(bridge, "node_xy") else None
    deadline, cancel = time.monotonic() + SPOT_WAIT_S, execution.cancel_requested
    other = None
    try:
        while (
            xy is not None and (other := still_there(parker.poses(), robot, xy, other)) is not None
        ):
            if robot not in parker.wanted:
                logger.info("%s waits for %s to leave %s", robot, other, target)
            parker.wanted[robot] = other
            if cancel.is_set():
                return NavigationResult(
                    f"wait:{target}", "navigate", GoalStatus.STATUS_CANCELED, False
                )
            come_closer(parker, execution, xy, other)
            now = time.monotonic()
            if other in at_work(parker) and other not in parker.wanted:
                deadline = now + SPOT_WAIT_S
            if now >= min(deadline, getattr(execution, "deadline", deadline)):
                why = f"{target} is still held by {other} (within {CLEARED_M} m of it)"
                return NavigationResult(
                    f"wait:{target}", "navigate", GoalStatus.STATUS_ABORTED, False, {"error": why}
                )
            with contextlib.suppress(asyncio.TimeoutError, TimeoutError):
                await asyncio.wait_for(cancel.wait(), 1.0)
        await stop_closer(parker, robot)
        if robot in parker.wanted:  # it did wait
            await clear_costmaps(bridge, robot)
        return None
    finally:
        await stop_closer(parker, robot)
        parker.wanted.pop(robot, None)


def still_there(poses: dict, robot: str, xy, waited: str | None) -> str | None:
    """The robot on the goal: the one already waited for until it is CLEARED_M away (S10 after dd6b88b: jackal1
    shuffled a few cm past HOLD_M, husky1 stopped waiting and drove into it), else a new one within HOLD_M."""
    if waited in poses and math.dist(poses[waited][:2], xy) <= CLEARED_M:
        return waited
    return holder(poses, robot, xy)
