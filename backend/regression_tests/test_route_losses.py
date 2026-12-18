"""A drive whose goal something stands on ends and says so (tasks/route_losses.py, hard-40 H26 in Gazebo)."""

from types import SimpleNamespace

from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from tasks.drive_failure import failure_from_result
from tasks.route_losses import LOSSES, RouteLosses

STAGING = (0.16, 26.4)
LOST = NavigationResult(
    "g", "follow_path", GoalStatus.STATUS_CANCELED, False, {"invalid_path": True}
)
GAVE_UP = NavigationResult("g", "follow_path", GoalStatus.STATUS_ABORTED, False, {})


def drive(husky=(1.8, 26.7, 0.0), mir=(-0.7, 4.0, 0.0)):
    bridge = SimpleNamespace(poses={"husky1": husky, "mir1": mir})
    return RouteLosses(bridge, "husky1", "staging", STAGING)


def test_the_last_loss_near_the_goal_ends_the_drive_as_blocked():
    losses = drive()
    results = [losses.lost(LOST) for _ in range(LOSSES)]
    assert results[:-1] == [None] * (LOSSES - 1)
    assert results[-1].aborted and "invalid_path" not in results[-1].values
    failure = failure_from_result(results[-1], {"target_node": "staging"})
    assert "staging is blocked" in failure["reason"] and failure["values"]["closed"]


def test_losses_far_from_the_goal_or_with_a_robot_near_it_do_not_count():
    for losses in (drive(husky=(-1.2, 17.6, 0.0)), drive(mir=(0.0, 25.0, 0.0))):
        assert [losses.lost(LOST) for _ in range(LOSSES * 3)] == [None] * (LOSSES * 3)


def test_nav2_giving_up_is_blocked_only_after_losses_near_the_goal():
    losses = drive()
    assert losses.explain(GAVE_UP) is GAVE_UP
    assert losses.lost(LOST) is None and losses.lost(LOST) is None
    assert losses.explain(GAVE_UP).values["closed"]
    done = NavigationResult("g", "follow_path", GoalStatus.STATUS_SUCCEEDED, True, {})
    assert losses.explain(done) is done


def test_a_drive_without_any_path_says_so():
    plan = NavigationResult("g", "/mir1/compute_path_to_pose", GoalStatus.STATUS_ABORTED, False, {})
    reason = failure_from_result(plan, {"target_node": "box_a_037"})["reason"]
    assert reason == "Navigation failed: Nav2 found no path to box_a_037"
