"""Peter's "close enough" rule for the backend's drives (tasks/arrival.py, his navigator.py CLOSE_ENOUGH_M = 0.5 m):
a drive Nav2 gives up on this close to its goal counts as arrived. S10 on his dd6b88b: husky1 stood 6 cm from
box_a_037, 1 rad off its heading, and stalled three times."""

from types import SimpleNamespace

import pytest

from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from tasks.arrival import close_enough

GOAL = (-0.49, 2.3)  # box_a_037


def bridge(pose):
    return SimpleNamespace(poses={"husky1": pose} if pose else {}, node_xy=lambda node: GOAL)


def drive(status=GoalStatus.STATUS_ABORTED, **kw):
    return NavigationResult(
        "g", "follow_path", status, status == GoalStatus.STATUS_SUCCEEDED, {}, **kw
    )


def test_a_drive_given_up_6_cm_from_its_goal_counts_as_arrived():
    result = close_enough(bridge((-0.46, 2.25, 1.04)), "husky1", "box_a_037", drive())
    assert result.success and result.status == GoalStatus.STATUS_SUCCEEDED
    assert result.values == {"close_enough_m": 0.06}


@pytest.mark.parametrize(
    ("pose", "result"),
    [
        ((0.2, 2.3, 0.0), drive()),  # 0.69 m away: not close enough
        ((-0.46, 2.25, 0.0), drive(timed_out=True)),  # a timeout is not Nav2 giving up
        ((-0.46, 2.25, 0.0), drive(GoalStatus.STATUS_CANCELED)),  # canceled stays canceled
        (None, drive()),  # no pose known
    ],
)
def test_otherwise_the_failure_stays(pose, result):
    assert close_enough(bridge(pose), "husky1", "box_a_037", result) is result
