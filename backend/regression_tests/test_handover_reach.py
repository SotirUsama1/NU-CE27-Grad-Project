"""Only robots Nav2 can drive from the handover spot to the goal are offered (tasks/handover_reach.py). H12 handover
run 3, 2026-12-23: mir1 took A-037 over and then had no path to the dock."""

from types import SimpleNamespace

import pytest

from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from tasks.handover_reach import reaching


class Bridge:
    def __init__(self, drives):
        self.drives, self.asked = drives, []

    def node_xy(self, node):
        return {"box_a_037": (-0.8, 2.3), "dock": (-1.2, 24.0)}.get(node)

    def _travel_heading(self, robot, xy):
        return 0.0

    async def path_action(self, robot, name, kind, args, timeout, cancel):
        self.asked.append((robot, args["use_start"], args["start"]))
        ok = robot in self.drives
        status = GoalStatus.STATUS_SUCCEEDED if ok else GoalStatus.STATUS_ABORTED
        return NavigationResult("g", name, status, ok, {"path": {"poses": []}} if ok else {})


@pytest.mark.asyncio
async def test_a_robot_with_no_path_from_the_spot_to_the_goal_is_not_offered():
    bridge = Bridge({"jackal1"})
    dispatcher = SimpleNamespace(rosbridge_client=bridge, redis=None)
    assert await reaching(dispatcher, ["mir1", "jackal1"], "box_a_037", "dock") == ["jackal1"]
    assert all(
        use_start for _, use_start, _ in bridge.asked
    )  # planned from the spot, not the robot
