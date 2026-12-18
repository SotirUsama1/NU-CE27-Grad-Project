"""A robot whose goal is busy waits at the free wait spot nearest to that goal, whichever robot it is
(tasks/parking/closer.py). S10_sonnet_belt, 2026-12-15: husky1 waited for the dock at its shelf, 22 m away."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tasks.dispatcher import TaskExecution
from tasks.parking import goal_wait, parker
from tasks.parking.closer import spot_near

NODES = json.loads((Path(__file__).parents[1] / "data/topo_graph.json").read_text())["nodes"]
DOCK = (NODES["dock"]["x"], NODES["dock"]["y"])
SHELF, ON_DOCK, AT_WAIT_DOCK = (-0.6, 2.2, 0.0), (-1.4, 24.2, 0.0), (-4.0, 25.5, 0.0)


class FakeDispatcher:
    """Drives to a wait spot last until ``arrive`` is set or they are canceled."""

    def __init__(self, poses):
        self.rosbridge_client = SimpleNamespace(poses=poses, node_xy=lambda n: DOCK)
        self.topo_graph = SimpleNamespace(
            ensure_loaded=lambda: SimpleNamespace(nodes=NODES, neighbors=lambda n: [])
        )
        self.db = SimpleNamespace(update_robot_telemetry=self._telemetry)
        self.driven, self.canceled, self.arrive = [], [], asyncio.Event()
        self.park = parker.Parker(self)

    async def _telemetry(self, robot, current_node):
        self.at = (robot, current_node)

    async def _release_stopped_execution(self, run):
        return None

    async def _navigate_reserved(self, run, spot):
        assert (
            await goal_wait.wait_for_goal(self.park, run, spot) is None
        )  # no wait within the wait
        self.driven.append((run.robot_id, spot))
        stop, arrive = (asyncio.create_task(e.wait()) for e in (run.cancel_requested, self.arrive))
        await asyncio.wait({stop, arrive}, return_when=asyncio.FIRST_COMPLETED)
        stop.cancel(), arrive.cancel()
        if run.cancel_requested.is_set():
            self.canceled.append(spot)
        return SimpleNamespace(success=self.arrive.is_set())


def waiting_for_dock(robot, other, third):
    d = FakeDispatcher({robot: SHELF, other: ON_DOCK, third: AT_WAIT_DOCK})
    execution = TaskExecution("m1", robot, None)
    return d, execution, asyncio.create_task(goal_wait.wait_for_goal(d.park, execution, "dock"))


@pytest.mark.asyncio
@pytest.mark.parametrize("robot,other", [("husky1", "mir1"), ("mir1", "husky1"), ("new9", "mir1")])
async def test_any_robot_waits_near_its_busy_goal_and_drives_on_once_it_is_free(robot, other):
    """wait_dock is taken and wait_dock_2 is where the robot on the dock will go: so the third one."""
    d, _, wait = waiting_for_dock(robot, other, "jackal1")
    await asyncio.sleep(0.05)
    assert d.driven == [(robot, "wait_dock_3")] and "wait_dock_3" in d.park.taken(other)
    d.rosbridge_client.poses[other] = (2.5, 26.0, 0.0)  # the dock is free while it still drives
    assert await asyncio.wait_for(wait, 3) is None
    assert d.canceled == ["wait_dock_3"] and d.park.closer == {} and d.park.wanted == {}


@pytest.mark.asyncio
async def test_it_stays_at_the_wait_spot_until_the_goal_is_free():
    d, execution, wait = waiting_for_dock("husky1", "mir1", "jackal1")
    d.arrive.set()
    await asyncio.sleep(0.05)
    d.rosbridge_client.poses["husky1"] = (7.4, 26.1, 0.0)
    await asyncio.sleep(1.2)  # another look at the goal
    assert len(d.driven) == 1 and d.at == ("husky1", "wait_dock_3") and not wait.done()
    execution.cancel_requested.set()
    assert not (await asyncio.wait_for(wait, 3)).success and d.park.closer == {}


def test_a_robot_already_near_its_goal_stays():
    d = SimpleNamespace(
        topo_graph=SimpleNamespace(ensure_loaded=lambda: SimpleNamespace(nodes=NODES))
    )
    d.rosbridge_client = SimpleNamespace(poses={"husky1": (2.5, 21.0, 0.0), "mir1": ON_DOCK})
    assert spot_near(parker.Parker(d), "husky1", DOCK, "mir1") is None


def test_the_map_has_shared_wait_spots_all_over_the_floor():
    shared = [n for n in NODES.values() if n["type"] == "wait" and "robot" not in n]
    assert len(shared) == 8
