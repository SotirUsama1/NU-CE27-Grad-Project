"""What a stalled drive's failure says about the robot's unstick, from the pick bridge's own fields (drive_failure.py)."""

import pytest

from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from tasks.drive_failure import failure_from_result, recover_stalled_drive
from tasks.obstacle_picture import last_resort

NAV = {"id": "t1", "primitive_type": "NAVIGATE_TO", "target_node": "dock"}


class Says:  # what the bridge passes on from unstick.py
    def __init__(self, **said):
        self.said = {"error": "", **said}

    async def run(self, robot, box, mode, spot=None):
        return self.said


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "escaped", "moved", "success", "detail"),
    [
        # H12 2026-12-26: husky1 left the keep-out zone, and the LLM was told that it did not move
        ("RECOVERED", True, 0.27, True, ""),
        # H26: it stepped back from the block on the staging place, which still stands there: a picture is taken
        ("RECOVERED", None, 0.63, False, "it moved 0.63 m away from something close"),
        ("RECOVERED", None, 0.0, False, "the robot did not move"),
        ("NOT_RECOVERED", False, 1.83, False, "still inside the keep-out zone"),
    ],
)
async def test_only_leaving_the_keep_out_zone_counts_as_out(
    status, escaped, moved, success, detail
):
    result = NavigationResult("g1", "follow_path", GoalStatus.STATUS_ABORTED, False, {})
    failure = failure_from_result(result, NAV)
    assert failure is not None
    error = "still inside the keep-out zone" if escaped is False else ""
    picker = Says(status=status, escaped=escaped, moved_m=moved, error=error)
    await recover_stalled_drive(picker, "husky1", NAV, result, failure)
    recovery = failure["values"]["recovery"]
    assert recovery["success"] is success and recovery["moved_m"] == moved
    assert detail in recovery["detail"]
    assert last_resort(NAV, result, failure) is not success
