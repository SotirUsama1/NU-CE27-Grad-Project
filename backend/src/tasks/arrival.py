"""Peter's "close enough" rule (warehouse_navigation warehouse_nav/navigator.py, CLOSE_ENOUGH_M), for the backend's
own drives: a drive Nav2 stalls on or gives up this close to its goal counts as arrived. His comment: Nav2's controller
sometimes cannot make the last small correction. S10 on his dd6b88b: husky1 stood 6 cm from box_a_037, 1 rad off its
heading, and stalled three times on a 0.08 rad/s turn the Husky does not follow. The pick after a drive lines the robot
up at the shelf itself (his go_to.py and pick.py), and a put on the floor needs no exact heading."""

from __future__ import annotations

import logging
import math
from dataclasses import replace

from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from tasks.parking.brake import set_park

logger = logging.getLogger(__name__)

CLOSE_ENOUGH_M = 0.5  # navigator.py's value


def close_enough(
    bridge, robot: str, target: str | None, result: NavigationResult
) -> NavigationResult:
    """The drive's result, or a success when Nav2 gave up (STATUS_ABORTED, not a timeout) within CLOSE_ENOUGH_M."""
    if (
        result.success
        or result.timed_out
        or result.status != GoalStatus.STATUS_ABORTED
        or not target
    ):
        return result
    pose = (getattr(bridge, "poses", None) or {}).get(robot)
    goal = bridge.node_xy(target) if hasattr(bridge, "node_xy") else None
    if pose is None or goal is None or (off := math.dist(pose[:2], goal)) > CLOSE_ENOUGH_M:
        return result
    logger.info("%s stopped %.2f m from %s: close enough, arrived", robot, off, target)
    values = {**result.values, "close_enough_m": round(off, 2)}
    return replace(result, status=GoalStatus.STATUS_SUCCEEDED, success=True, values=values)


async def end_of_drive(bridge, robot: str, target: str | None, result: NavigationResult):
    """After a drive, whatever its result: parked where it stands (tasks/parking/brake.py), then Peter's rule."""
    await set_park(bridge, robot, True)
    return close_enough(bridge, robot, target, result)
