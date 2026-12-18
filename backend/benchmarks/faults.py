"""Benchmark faults: a Nav2 abort at a node, a blocked inspection (C5), from C6 a failed pick and from C7 a
drive stalled once (sim_mock too; benchmarks.sim_picker stands in for the pick bridge that recovers it)."""

from __future__ import annotations

from helpers.config import get_settings
from stores.ros.pick_store import PickStore
from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from tasks.dispatcher import Dispatcher

from .live_faults import LiveFaults
from .scenarios import Fault
from .sim_picker import SimPicker


def navigation_fault(fault: Fault | None, robot: str, target: str) -> str:
    if (
        fault
        and fault.kind == "nav2_abort"
        and fault.node == target
        and (fault.robot_id is None or robot == fault.robot_id)
    ):
        return fault.reason
    return ""


class FaultDispatcher(Dispatcher):
    def __init__(self, *args, fault: Fault | None, gazebo: bool, **kwargs):
        bridge = kwargs.get("rosbridge_client")
        if (
            gazebo and bridge is not None and get_settings().ROBOT_CARGO
        ):  # C6 T021: pick.py on the robots
            kwargs["picker"] = PickStore(bridge.url)
        elif fault and fault.kind == "nav2_stall_once" and kwargs.get("picker") is None:
            kwargs["picker"] = SimPicker()
        super().__init__(*args, **kwargs)
        self.fault = fault
        self.gazebo = gazebo
        self.pick_failed = False
        self.stalled = False
        self.live = LiveFaults(fault)

    def _pick_failure(self, task) -> NavigationResult | None:
        """C6 US7: the first WAIT_FOR_LOAD of the mission fails once, as pick.py reports NOT_REACHABLE."""
        fault = self.fault
        if not fault or fault.kind != "pick_fail" or task["primitive_type"] != "WAIT_FOR_LOAD":
            return None
        if self.pick_failed:
            return None
        self.pick_failed = True
        values = {
            "reason": fault.reason,
            "pick_status": "NOT_REACHABLE",
            "node_id": task["target_node"],
        }
        return NavigationResult(
            f"pick:{task['id']}", "pick", GoalStatus.STATUS_ABORTED, False, values
        )

    async def _run_primitive(self, robot_id, task, lease, source_node, execution):
        fault = self.fault
        if failed := self._pick_failure(task) or self.live.check(robot_id, task):
            return failed
        if fault and task["target_node"] == fault.node:
            if fault.kind == "block_inspection" and task["primitive_type"] == "INSPECT_ZONE":
                redis = self.redis.redis
                assert redis is not None
                await redis.set(f"sim:zone_blocked:{fault.node}", "1")
            stall = fault.kind == "nav2_stall_once" and not self.stalled
            if stall and task["primitive_type"] == "NAVIGATE_TO":
                self.stalled = True
                values = {"reason": fault.reason}
                return NavigationResult(
                    f"stall:{task['id']}", "follow_path", GoalStatus.STATUS_ABORTED, False, values
                )
            if self.gazebo and task["primitive_type"] == "NAVIGATE_TO":
                reason = navigation_fault(fault, robot_id, task["target_node"])
                if reason:
                    return NavigationResult(
                        f"benchmark:{task['id']}",
                        "follow_path",
                        GoalStatus.STATUS_ABORTED,
                        False,
                        {"reason": reason},
                    )
        return await super()._run_primitive(robot_id, task, lease, source_node, execution)
