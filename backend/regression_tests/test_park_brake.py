"""Peter's park brake around the backend's drives (tasks/parking/brake.py), as his navigator.py does: released before a
drive, parked after it. 2026-12-15: 6 of 6 open-floor drives with the brake off, 2 of 6 while parked every 5 s."""

import time
from types import SimpleNamespace

import pytest

from helpers.config import get_settings
from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from tasks import dispatcher
from tasks.arrival import end_of_drive
from tasks.dispatcher import CorridorBusy, Dispatcher, TaskExecution
from tasks.parking import brake


class Bridge:
    connected = True

    def __init__(self):
        self.calls = []

    async def _call_service(self, service, args, timeout):
        self.calls.append((service, args["data"]))
        return {}


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    brake.failed_at.clear()
    monkeypatch.setattr(get_settings(), "ROBOT_CARGO", True)


@pytest.mark.parametrize("free", [True, False])
@pytest.mark.asyncio
async def test_the_brake_is_released_only_once_the_route_is_reserved(monkeypatch, free):
    """S10 of 2026-12-15: mir1's route was refused 42 times, each try released the brake and left it off."""
    monkeypatch.setattr(dispatcher, "in_the_way", lambda *_: False)
    bridge, d = Bridge(), Dispatcher.__new__(Dispatcher)

    async def lock(*_, **__):
        return free

    async def path_action(*_):
        bridge.calls.append("drive")
        return NavigationResult("g", "follow_path", GoalStatus.STATUS_SUCCEEDED, True)

    bridge.path_action = path_action
    d.rosbridge_client, d._parker, d.excluded_edges = bridge, None, set()
    d._path_reservations = SimpleNamespace(segments=lambda path, xy: (["lock:cell:0:0"], {}))
    d.redis = SimpleNamespace(acquire_segment_lock=lock)
    run = TaskExecution("m1", "mir1", None)
    drive = d._follow_reserved(run, "dock", (0, 0), 1, {"header": {}}, time.monotonic() + 9)
    if free:
        await end_of_drive(bridge, "mir1", "dock", await drive)
        assert bridge.calls == [("/mir1/park", False), "drive", ("/mir1/park", True)]
    else:
        with pytest.raises(CorridorBusy):
            await drive
        assert bridge.calls == []


def answers(bridge, *results):
    """The bridge's next park calls: an exception is raised, anything else returned."""
    queue = list(results)

    async def call(service, args, timeout):
        bridge.calls.append(args["data"])
        result = queue.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    bridge._call_service = call
    return bridge


@pytest.mark.asyncio
async def test_a_slow_answer_does_not_leave_the_robot_parked():
    bridge = answers(Bridge(), TimeoutError(), TimeoutError(), {"success": True})
    assert not await brake.set_park(bridge, "mir1", True)  # a park timed out
    assert await brake.set_park(bridge, "mir1", False)  # the next drive still releases, second try
    assert bridge.calls == [True, False, False]


@pytest.mark.asyncio
async def test_a_failed_park_is_asked_again_later_and_a_missing_brake_once(monkeypatch):
    bridge = answers(Bridge(), {"success": False}, {"success": True}, RuntimeError("no service"))
    assert not await brake.set_park(bridge, "mir1", True)
    assert not await brake.set_park(bridge, "mir1", True)  # too soon: not asked
    assert bridge.calls == [True]
    monkeypatch.setattr(brake, "ASK_AGAIN_S", 0.0)
    assert await brake.set_park(bridge, "mir1", True)
    assert not await brake.set_park(
        bridge, "robot0", False
    )  # no such service: one try, no exception
    assert bridge.calls == [True, True, False]
    assert not await brake.set_park(SimpleNamespace(connected=False), "husky1", True)
