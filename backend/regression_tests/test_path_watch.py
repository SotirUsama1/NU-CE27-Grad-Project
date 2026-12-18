"""A robot keeps its reserved route while that route is free, even when Nav2 would now draw another one
(stores/ros/path_watch.py). S10, 2026-12-15: jackal1 stopped for such a route and mir1 took the aisle."""

import asyncio
from types import SimpleNamespace

import pytest

from stores.ros import path_watch
from stores.ros.RosBridgeStore import GoalStatus, NavigationResult


def route(y):
    points = [(x / 2, y) for x in range(21)]
    return {
        "header": {"frame_id": "map"},
        "poses": [
            {"header": {"frame_id": "map"}, "pose": {"position": {"x": a, "y": b}}}
            for a, b in points
        ],
    }


RESERVED = route(0.0)
SAME, OTHER, NONE = route(0.1), route(3.0), None


class Bridge:
    def __init__(self, fresh, valid):
        self.fresh, self.valid, self.checked = fresh, valid, []

    async def path_action(self, *_args):
        await asyncio.sleep(0)
        if self.fresh is None:
            return NavigationResult("p", "compute", GoalStatus.STATUS_ABORTED, False)
        return NavigationResult(
            "p", "compute", GoalStatus.STATUS_SUCCEEDED, True, {"path": self.fresh}
        )

    async def _call_service(self, service, args):
        self.checked.append(service)
        assert args == {"path": RESERVED}  # the route it drives, not the fresh one
        if isinstance(self.valid, Exception):
            raise self.valid
        return {"is_valid": self.valid, "invalid_pose_indices": []}


def settle(monkeypatch, keep=True):
    monkeypatch.setattr(path_watch, "LOOK_S", 0.001)
    settings = SimpleNamespace(NAV_KEEP_FREE_ROUTE=keep)
    monkeypatch.setattr(path_watch, "get_settings", lambda: settings)


async def stops(bridge) -> bool:
    watch = asyncio.create_task(path_watch.watch_path(bridge, "jackal1", RESERVED))
    done, _ = await asyncio.wait({watch}, timeout=0.3)
    watch.cancel()
    await asyncio.gather(watch, return_exceptions=True)
    return bool(done)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fresh", "valid", "stop"),
    [
        (OTHER, True, False),  # another route, its own is free: drives on
        (NONE, True, False),  # no fresh route for a moment, its own is free: drives on
        (OTHER, False, True),  # its own is blocked
        (NONE, False, True),
        (OTHER, RuntimeError("no such service"), True),  # no answer: as before
        (OTHER, TimeoutError(), True),
    ],
)
async def test_it_stops_only_when_its_own_route_is_blocked(monkeypatch, fresh, valid, stop):
    settle(monkeypatch)
    bridge = Bridge(fresh, valid)
    assert await stops(bridge) is stop
    assert set(bridge.checked) == {"/jackal1/is_path_valid"}


@pytest.mark.asyncio
async def test_the_same_route_again_needs_no_second_question(monkeypatch):
    settle(monkeypatch)
    bridge = Bridge(SAME, False)
    assert await stops(bridge) is False and bridge.checked == []


@pytest.mark.asyncio
async def test_with_the_setting_off_another_route_stops_it_as_before(monkeypatch):
    settle(monkeypatch, keep=False)
    bridge = Bridge(OTHER, True)
    assert await stops(bridge) is True and bridge.checked == []
