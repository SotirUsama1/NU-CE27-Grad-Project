"""Group 3 (docs/plans/PLAN.md, #15): a robot that has finished leaves for a wait spot, and a drive waits for a
robot standing on its goal. S10 2026-12-14: jackal1 stayed on the dock after its check; husky1 failed 3 drives."""

import asyncio
from types import SimpleNamespace

import pytest

from tasks.parking import goal_wait, parker
from tasks.parking.spots import choose_spot, holder

NODES = {
    "dock": {"type": "dock", "x": -1.84, "y": 24.2},
    "wait_jackal1": {"type": "wait", "robot": "jackal1", "x": 4.0, "y": 7.5},
    "wait_a": {"type": "wait", "x": 0.0, "y": 20.0},
    "wait_b": {"type": "wait", "x": 0.0, "y": 10.0},
}
GRAPH = SimpleNamespace(nodes=NODES)
ON_DOCK = {"jackal1": (-1.2, 24.1, 0.0), "husky1": (0.2, 20.1, 0.0)}  # husky1 on wait_a


def test_where_a_robot_waits():
    """Nothing queued: its own spot; work queued: the nearest free one (husky1 is on wait_a); none free: its
    own; already near a wait spot: stays."""
    assert choose_spot(GRAPH, "jackal1", ON_DOCK, [], set()) == "wait_jackal1"
    assert choose_spot(GRAPH, "jackal1", ON_DOCK, ["box_a_037"], set()) == "wait_b"
    assert choose_spot(GRAPH, "jackal1", ON_DOCK, ["x"], {"wait_b"}) == "wait_jackal1"
    assert choose_spot(GRAPH, "jackal1", {"jackal1": (4.2, 7.4, 0.0)}, [], set()) is None


def test_who_holds_a_goal():
    assert holder(ON_DOCK, "husky1", (-1.84, 24.2)) == "jackal1"
    assert holder(ON_DOCK, "jackal1", (-1.84, 24.2)) is None  # husky1 is 3.5 m away


def fake_parker(poses, **db):
    dispatcher = SimpleNamespace(
        rosbridge_client=SimpleNamespace(
            poses=poses, node_xy=lambda n: (NODES[n]["x"], NODES[n]["y"])
        ),
        topo_graph=SimpleNamespace(ensure_loaded=lambda: GRAPH),
        db=SimpleNamespace(**db),
    )
    park = parker.Parker(dispatcher)
    park.started = []
    park._start = lambda robot, spot: park.started.append((robot, spot))
    return park


async def _list(value):
    return value


@pytest.mark.asyncio
async def test_an_idle_robot_leaves_after_a_while_or_at_once_when_asked(monkeypatch):
    park = fake_parker(
        dict(ON_DOCK), queued_targets=lambda r: _list([]), clear_way_requests=lambda: _list([])
    )
    await park.tick([{"id": "jackal1"}])
    assert park.started == []  # just became idle
    monkeypatch.setattr(parker, "PARK_AFTER_S", 0.0)
    park._next = 0.0
    await park.tick([{"id": "jackal1"}])
    assert park.started == [("jackal1", "wait_jackal1")]
    asked = fake_parker(
        dict(ON_DOCK),
        queued_targets=lambda r: _list([]),
        clear_way_requests=lambda: _list(["jackal1"]),
    )
    monkeypatch.setattr(parker, "PARK_AFTER_S", 99.0)
    await asked.tick([{"id": "jackal1"}])
    assert asked.started == [("jackal1", "wait_b")]  # a CLEAR_WAY named it: the nearest free spot


@pytest.mark.asyncio
async def test_a_robot_whose_next_drive_goes_where_it_stands_stays(monkeypatch):
    monkeypatch.setattr(parker, "PARK_AFTER_S", 0.0)
    park = fake_parker(
        dict(ON_DOCK),
        queued_targets=lambda r: _list(["dock"]),
        clear_way_requests=lambda: _list([]),
    )
    await park.tick([{"id": "jackal1"}])
    assert park.started == []


@pytest.mark.asyncio
async def test_a_drive_waits_for_the_robot_on_its_goal_then_fails_with_the_reason(monkeypatch):
    poses = dict(ON_DOCK)
    park = fake_parker(poses)
    execution = SimpleNamespace(robot_id="husky1", cancel_requested=asyncio.Event())
    waiting = asyncio.create_task(goal_wait.wait_for_goal(park, execution, "dock"))
    await asyncio.sleep(0.05)
    assert park.wanted == {"husky1": "jackal1"}  # so an idle jackal1 leaves at once
    poses["jackal1"] = (4.0, 7.5, 0.0)
    assert await asyncio.wait_for(waiting, 3) is None and park.wanted == {}
    poses["jackal1"] = (-1.2, 24.1, 0.0)
    monkeypatch.setattr(goal_wait, "SPOT_WAIT_S", 0.0)
    failed = await goal_wait.wait_for_goal(park, execution, "dock")
    assert failed.aborted and "held by jackal1" in failed.values["error"]
