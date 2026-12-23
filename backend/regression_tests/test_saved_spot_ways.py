"""A straight path through a saved spot tries every way round it, shortest first (tasks/saved_spot_ways.py). H12
handover run 4, 2026-12-23: Nav2's path along the shortest still passed the spot, and mir1's drive failed at once."""

import asyncio
import time
from types import SimpleNamespace

import pytest

from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from tasks import path_request
from tasks.detour_registry import clear_detour, detour_of


def result(ok):
    status = GoalStatus.STATUS_SUCCEEDED if ok else GoalStatus.STATUS_ABORTED
    return NavigationResult("g", "p", status, ok, {"path": {"poses": []}} if ok else {})


@pytest.mark.asyncio
async def test_the_next_way_round_is_tried_when_the_first_is_refused(monkeypatch):
    ways = [
        {"label": "auto", "via": [[1, 1]], "robot": "mir1"},
        {"label": "auto", "via": [[2, 2]], "robot": "mir1"},
    ]
    tried = []

    async def ways_round(*_):
        return ways

    async def along(ask, redis, via, xy, goal, *_):
        tried.append(via)
        return result(via == [[2, 2]])

    async def straight(*_):
        return result(True)

    monkeypatch.setattr(path_request, "ways_round_saved_spots", ways_round)
    monkeypatch.setattr(path_request, "detour_path", along)
    monkeypatch.setattr(path_request, "_path", straight)
    bridge = SimpleNamespace(node_xy=lambda _: (0.0, 0.0), _travel_heading=lambda *_: 0.0)
    run = SimpleNamespace(
        robot_id="mir1", deadline=time.monotonic() + 60, cancel_requested=asyncio.Event()
    )
    try:
        plan = await path_request.request_path(
            SimpleNamespace(rosbridge_client=bridge, redis=None), run, "dock"
        )
        assert plan.success and tried == [[[1, 1]], [[2, 2]]] and detour_of(run)["via"] == [[2, 2]]
    finally:
        clear_detour(run)
