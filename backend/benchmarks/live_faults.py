"""Faults that depend on what the mission has done so far (docs/plans/hard-40.md, H28, H29, H31), for sim_mock and
Gazebo alike: the dispatcher asks before every step whether this one fails.

robot_stops      the first robot sent to ``node`` breaks down: every drive of it fails from then on
closed_to_others the way to the spot of box ``node`` is closed to every robot that carries another box
pick_then_drive  the first pick fails, then the first drive to ``node`` fails; both pass when tried again
"""

from __future__ import annotations

from stores.ros.RosBridgeStore import GoalStatus, NavigationResult

from .scenarios import Fault

DRIVE, LOAD = "NAVIGATE_TO", "WAIT_FOR_LOAD"


def failed(task: dict, action: str, reason: str, **values) -> NavigationResult:
    values = {"reason": reason, "node_id": task["target_node"], **values}
    return NavigationResult(f"live:{task['id']}", action, GoalStatus.STATUS_ABORTED, False, values)


class LiveFaults:
    def __init__(self, fault: Fault | None):
        self.fault = fault
        self.stopped: str | None = None  # the robot that broke down
        self.done: set[str] = set()  # the one-time failures that have happened

    def check(self, robot: str, task: dict) -> NavigationResult | None:
        rule = getattr(self, f"_{self.fault.kind}", None) if self.fault else None
        return rule(self.fault, robot, task) if rule else None

    def _robot_stops(self, fault, robot, task):
        if task["primitive_type"] != DRIVE:
            return None
        if self.stopped is None and task["target_node"] == fault.node:
            self.stopped = robot
        return failed(task, "follow_path", fault.reason) if robot == self.stopped else None

    def _closed_to_others(self, fault, robot, task):
        own = task["affinity_group"] == f"cargo_{fault.node}"
        if task["primitive_type"] != DRIVE or task["target_node"] != fault.node or own:
            return None
        return failed(task, "follow_path", fault.reason)

    def _pick_then_drive(self, fault, robot, task):
        kind = task["primitive_type"]
        if kind == LOAD and not self.done:
            self.done.add(LOAD)
            return failed(task, "pick", fault.reason, pick_status="NOT_REACHABLE")
        if kind == DRIVE and task["target_node"] == fault.node and DRIVE not in self.done:
            self.done.add(DRIVE)
            return failed(task, "follow_path", "Failed to make progress")
        return None
