"""A goal that something stands on (hard-40 H26 in Gazebo, 2026-12-16: a 1.4 m block on staging). The lidar marks only
the faces it sees, so Nav2 keeps finding a way round to the middle of the block: husky1 drove round it for six
minutes, 22 routes, and the supervisor was told only "Navigation failed". A drive that loses its route LOSSES times
close to its goal, with no other robot near, ends as ``closed`` and says so. Healthy runs took at most 4 routes."""

from __future__ import annotations

import logging
import math
from dataclasses import replace

from stores.ros.RosBridgeStore import GoalStatus, NavigationResult

logger = logging.getLogger(__name__)

LOSSES = 5
LOSSES_THEN_ABORT = 2  # enough when Nav2 itself gave up as well
NEAR_M = 3.0  # this close to the goal; another robot this close to it may be what is in the way


class RouteLosses:
    def __init__(self, bridge, robot: str, target: str, xy):
        self.bridge, self.robot, self.target, self.xy = bridge, robot, target, xy
        self.count = 0

    def _distance(self) -> float | None:
        """To the goal; None when the robot is not near it, or another robot is."""
        poses = getattr(self.bridge, "poses", None) or {}
        far = {robot: math.dist(pose[:2], self.xy) for robot, pose in poses.items()}
        mine = far.pop(self.robot, math.inf)
        return mine if mine <= NEAR_M and all(d > NEAR_M for d in far.values()) else None

    def _closed(self, result: NavigationResult, distance: float) -> NavigationResult:
        reason = (
            f"The way to {self.target} is blocked: {self.count} routes to it were lost, {self.robot} stands "
            f"{distance:.1f} m from it and no other robot is near it"
        )
        logger.warning(reason)
        values = {**result.values, "closed": True, "reason": reason}
        values.pop("invalid_path", None)
        return replace(result, status=GoalStatus.STATUS_ABORTED, success=False, values=values)

    def lost(self, result: NavigationResult) -> NavigationResult | None:
        """A route was lost: the drive's failure once there were LOSSES near the goal, else None (plan again)."""
        if (distance := self._distance()) is None:
            return None
        self.count += 1
        return self._closed(result, distance) if self.count >= LOSSES else None

    def explain(self, result: NavigationResult) -> NavigationResult:
        """The drive's own end; Nav2 giving up after LOSSES_THEN_ABORT losses near the goal means closed too."""
        if not result.aborted or self.count < LOSSES_THEN_ABORT:
            return result
        distance = self._distance()
        return result if distance is None else self._closed(result, distance)


def stopped(plan: NavigationResult, timed_out: bool) -> NavigationResult:
    """A drive that ends between two plans: canceled, or out of time."""
    status = GoalStatus.STATUS_UNKNOWN if timed_out else GoalStatus.STATUS_CANCELED
    return NavigationResult(plan.goal_id, plan.action, status, False, timed_out=timed_out)
