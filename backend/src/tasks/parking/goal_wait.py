"""A drive whose goal has another robot standing on it waits for that robot to leave instead of failing
(docs/plans/PLAN.md, group 3; S10: husky1 failed three drives to a dock jackal1 and mir1 stood at)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time

from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from tasks.parking.spots import HOLD_M, SPOT_WAIT_S, holder

logger = logging.getLogger(__name__)


async def wait_for_goal(parker, execution, target: str) -> NavigationResult | None:
    """None once no other robot stands within HOLD_M of the goal; a failure after SPOT_WAIT_S, with the reason.
    While it waits, ``parker.wanted`` names the robot on the goal, so an idle one leaves at once."""
    bridge, robot = parker.d.rosbridge_client, execution.robot_id
    xy = bridge.node_xy(target) if hasattr(bridge, "node_xy") else None
    deadline, cancel = time.monotonic() + SPOT_WAIT_S, execution.cancel_requested
    try:
        while xy is not None and (other := holder(parker.poses(), robot, xy)) is not None:
            if robot not in parker.wanted:
                logger.info("%s waits for %s to leave %s", robot, other, target)
            parker.wanted[robot] = other
            if cancel.is_set():
                return NavigationResult(
                    f"wait:{target}", "navigate", GoalStatus.STATUS_CANCELED, False
                )
            if time.monotonic() >= deadline:
                why = (
                    f"{target} is held by {other} (within {HOLD_M} m of it) for {SPOT_WAIT_S:.0f} s"
                )
                return NavigationResult(
                    f"wait:{target}", "navigate", GoalStatus.STATUS_ABORTED, False, {"error": why}
                )
            with contextlib.suppress(asyncio.TimeoutError, TimeoutError):
                await asyncio.wait_for(cancel.wait(), 1.0)
        return None
    finally:
        parker.wanted.pop(robot, None)
