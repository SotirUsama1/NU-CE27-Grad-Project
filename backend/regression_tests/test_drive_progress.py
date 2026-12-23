"""A task drive with the no-progress check (tasks/drive_progress.py): a stall becomes an ABORTED failure for the
supervisor, a real cancel stays a cancel, a drive out of time stays a timeout."""

import asyncio
from types import SimpleNamespace

from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from tasks import drive_progress
from tasks.drive_failure import failure_from_result
from tasks.obstacle_picture import last_resort

CANCELED = NavigationResult(
    "g1", "follow_path", GoalStatus.STATUS_CANCELED, False, {"invalid_path": True}
)
NAV = {"primitive_type": "NAVIGATE_TO", "target_node": "staging", "params": {}}


def drive(monkeypatch, stall=False, cancel=False, result=None):
    async def watch(dispatcher, execution, target, stop, report):
        if stall:
            await asyncio.sleep(0.01)
            report.update(
                reason="husky1 got no closer for 120 s on its way to staging", stuck_s=120
            )
            stop.stall()

    monkeypatch.setattr(drive_progress, "watch_progress", watch)
    real = asyncio.Event()
    execution = SimpleNamespace(robot_id="husky1", cancel_requested=real)

    async def navigate(run, target):
        stop = run.cancel_requested
        if cancel:
            stop.set()  # someone outside cancels the mission through the drive's event
        if result is not None:
            return result
        await stop.wait()  # the drive runs until it is stopped
        return CANCELED

    dispatcher = SimpleNamespace(rosbridge_client=object(), _navigate_reserved=navigate)
    out = asyncio.run(
        drive_progress.watched_drive(dispatcher, execution, {"target_node": "staging"})
    )
    assert execution.cancel_requested is real
    return out, real


def test_a_stall_is_an_aborted_failure_with_its_reason(monkeypatch):
    result, real = drive(monkeypatch, stall=True)
    assert result.status == GoalStatus.STATUS_ABORTED and not real.is_set()
    assert result.values["no_progress"]["stuck_s"] == 120 and "invalid_path" not in result.values
    failure = failure_from_result(result, NAV)
    assert failure["reason"].startswith("husky1 got no closer") and not failure["timed_out"]
    assert last_resort(NAV, result, failure)  # the picture is taken


def test_a_real_cancel_stays_a_cancel(monkeypatch):
    result, real = drive(monkeypatch, stall=False, cancel=True)
    assert result.status == GoalStatus.STATUS_CANCELED and real.is_set()


def test_a_drive_out_of_time_stays_a_timeout(monkeypatch):
    late = NavigationResult(
        "g1", "follow_path", GoalStatus.STATUS_UNKNOWN, False, {}, timed_out=True
    )
    assert drive(monkeypatch, result=late)[0] is late


def test_a_good_drive_is_unchanged(monkeypatch):
    done = NavigationResult("g1", "follow_path", GoalStatus.STATUS_SUCCEEDED, True, {})
    assert drive(monkeypatch, result=done)[0] is done
