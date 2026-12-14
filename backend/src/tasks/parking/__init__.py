"""Group 3 (docs/plans/PLAN.md): a robot that has finished leaves for a wait spot, a drive waits for a robot on its
goal, and a failed drive reports what is around it."""

from tasks.parking.goal_wait import wait_for_goal
from tasks.parking.parker import Parker
from tasks.parking.situation import add_seen

__all__ = ["Parker", "add_seen", "wait_for_goal"]
