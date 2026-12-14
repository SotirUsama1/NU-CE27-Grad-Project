"""A drive Nav2 finds no path for fails after NAV_NO_PATH_TRIES answers in a row, not at its 600 s deadline
(Gazebo S6 2026-12-13: husky1 stood 10 minutes in front of D-006's shelf, asking every 5 s)."""

import contextlib

import pytest

import tasks.dispatcher as dispatcher_module
from helpers.config import get_settings
from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from tasks.dispatcher import Dispatcher, TaskExecution
from tasks.parking import Parker

NO_PATH = NavigationResult("p", "compute_path_to_pose", GoalStatus.STATUS_ABORTED, False)
PATH = NavigationResult(
    "p", "compute_path_to_pose", GoalStatus.STATUS_SUCCEEDED, True, {"path": []}
)
ARRIVED = NavigationResult("f", "follow_path", GoalStatus.STATUS_SUCCEEDED, True)
BLOCKED = NavigationResult(
    "f", "follow_path", GoalStatus.STATUS_ABORTED, False, {"invalid_path": True}
)


class Graph:
    def __init__(self):
        self.nodes = {"box_d_006": {}}

    def ensure_loaded(self):
        return self


class Bridge:
    def node_xy(self, _target):
        return (0.0, 0.0)


def dispatcher(plans, follows=()):
    """A Dispatcher whose Nav2 answers the route requests with `plans` and the drives with `follows`."""
    d = Dispatcher.__new__(Dispatcher)
    d.rosbridge_client, d.topo_graph, d._path_reservations = Bridge(), Graph(), object()
    d._parker = Parker(d)  # no poses: no robot holds the goal
    plans, follows, d.asked = list(plans), list(follows), []

    async def compute(_execution, target):
        d.asked.append(target)
        return plans.pop(0)

    async def follow(*_args):
        return follows.pop(0)

    async def release(_execution):
        return None

    d._compute_path, d._follow_reserved, d._release_stopped_execution = compute, follow, release
    return d


@pytest.fixture
def waits(monkeypatch):
    """The waits between route requests, without waiting them."""
    seen = []

    async def no_wait(awaitable, timeout):
        seen.append(timeout)
        with contextlib.suppress(Exception):
            awaitable.close()
        raise TimeoutError

    monkeypatch.setattr(dispatcher_module.asyncio, "wait_for", no_wait)
    return seen


@pytest.mark.asyncio
async def test_no_path_fails_after_the_tries_in_a_row(waits):
    d = dispatcher([NO_PATH] * 20)
    result = await d._navigate_reserved(TaskExecution("m1", "husky1", None), "box_d_006")
    tries = get_settings().NAV_NO_PATH_TRIES
    assert (
        result.aborted and not result.timed_out
    )  # a failure: the unstick and the supervisor take over
    assert len(d.asked) == tries == 6
    assert waits == [1.0, 2.0, 4.0, 5.0, 5.0]  # about 17 s, not 600


@pytest.mark.asyncio
async def test_a_path_found_again_resets_the_count(waits):
    # 5 no-path answers, a path that a robot then blocks, 5 more no-path answers, a path to the end
    plans = [NO_PATH] * 5 + [PATH] + [NO_PATH] * 5 + [PATH]
    d = dispatcher(plans, follows=[BLOCKED, ARRIVED])
    result = await d._navigate_reserved(TaskExecution("m1", "husky1", None), "box_d_006")
    assert result is ARRIVED
    assert len(d.asked) == 12


@pytest.mark.asyncio
async def test_a_path_after_a_few_no_path_answers_is_driven(waits):
    d = dispatcher([NO_PATH, NO_PATH, PATH], follows=[ARRIVED])
    result = await d._navigate_reserved(TaskExecution("m1", "husky1", None), "box_d_006")
    assert result is ARRIVED and len(d.asked) == 3
