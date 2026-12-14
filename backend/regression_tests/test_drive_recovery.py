"""C7 US3: a drive Nav2 aborts gets a recovery (pick bridge unstick) before its failure is recorded (plan D7)."""

import asyncio

import pytest

from benchmarks.sim_picker import SimPicker
from helpers.config import get_settings
from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from tasks.drive_failure import failure_from_result, recover_stalled_drive

NAV = {"id": "t1", "primitive_type": "NAVIGATE_TO", "target_node": "box_a_009"}


def aborted(action="follow_path", timed_out=False, **values):
    status = GoalStatus.STATUS_UNKNOWN if timed_out else GoalStatus.STATUS_ABORTED
    return NavigationResult("g1", action, status, False, values, timed_out=timed_out)


async def recovered(result, task=NAV, picker=None):
    picker = SimPicker() if picker is None else picker
    failure = failure_from_result(result, task)
    assert failure is not None
    await recover_stalled_drive(picker, "jackal1", task, result, failure)
    return failure, picker


@pytest.mark.asyncio
async def test_a_stalled_drive_is_recovered_before_its_failure_is_recorded(monkeypatch):
    monkeypatch.setattr(get_settings(), "LOAD_UNLOAD_DELAY_S", 0.0)
    failure, picker = await recovered(aborted(reason="Failed to make progress"))
    assert picker.calls == [("jackal1", "unstick")]
    assert failure["node_id"] == "box_a_009" and failure["reason"] == "Navigation failed"
    assert failure["values"]["reason"] == "Failed to make progress"
    assert failure["values"]["recovery"]["ran"] and failure["values"]["recovery"]["success"]


@pytest.mark.asyncio
@pytest.mark.parametrize("result", [aborted(timed_out=True), aborted(invalid_path=True)])
async def test_a_timeout_or_an_invalidated_path_gets_the_recovery_too(result, monkeypatch):
    monkeypatch.setattr(get_settings(), "LOAD_UNLOAD_DELAY_S", 0.0)
    failure, picker = await recovered(result)
    assert picker.calls == [("jackal1", "unstick")] and failure["values"]["recovery"]["success"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("result", "task"),
    [
        (NavigationResult("g1", "follow_path", GoalStatus.STATUS_CANCELED, False, {}), NAV),
        (aborted("pick", reason="NOT_REACHABLE"), {**NAV, "primitive_type": "WAIT_FOR_LOAD"}),
        (aborted("inspect_zone", reason="blocked"), {**NAV, "primitive_type": "INSPECT_ZONE"}),
    ],
)
async def test_no_recovery_after_a_cancel_a_pick_or_an_inspection(result, task):
    failure, picker = await recovered(result, task)
    assert picker.calls == [] and "recovery" not in (failure["values"] or {})


@pytest.mark.asyncio
async def test_the_setting_turns_it_off_and_without_a_bridge_it_says_so(monkeypatch):
    monkeypatch.setattr(get_settings(), "NAV_STALL_RECOVERY", False)
    failure, picker = await recovered(aborted())
    assert picker.calls == [] and "recovery" not in failure["values"]
    monkeypatch.setattr(get_settings(), "NAV_STALL_RECOVERY", True)
    failure = failure_from_result(aborted(), NAV)
    assert failure is not None
    await recover_stalled_drive(None, "jackal1", NAV, aborted(), failure)
    assert failure["values"]["recovery"]["ran"] is False


class SlowPicker:
    async def run(self, robot, box, mode, spot=None):
        await asyncio.sleep(5)


@pytest.mark.asyncio
async def test_a_recovery_that_does_not_answer_in_time_is_an_error(monkeypatch):
    monkeypatch.setattr(get_settings(), "NAV_STALL_RECOVERY_TIMEOUT_S", 0.05)
    failure, _ = await recovered(aborted(), picker=SlowPicker())
    assert failure["values"]["recovery"]["status"] == "ERROR"
    assert failure["values"]["recovery"]["success"] is False


class ClearOnly:  # unstick.py when the robot already stood in free space: costmaps cleared, no move
    async def run(self, robot, box, mode, spot=None):
        return {"status": "RECOVERED", "cleared": ["local"], "escaped": None, "moved_m": 0.0}


@pytest.mark.asyncio
async def test_a_costmap_clear_alone_is_not_reported_as_getting_out():
    """S9 2026-12-14: 'RECOVERED' with moved_m 0 read as 'unstick worked'; the LLM retried, three times."""
    failure, _ = await recovered(aborted(), picker=ClearOnly())
    recovery = failure["values"]["recovery"]
    assert recovery["success"] is False and recovery["moved_m"] == 0.0
    assert recovery["detail"] == "only the costmaps were cleared; the robot did not move"
