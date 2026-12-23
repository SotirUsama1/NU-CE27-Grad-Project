"""The dock deadlock (S10 on Peter's dd6b88b): jackal1 had to leave the dock for its home 17 m away, its route crossed
the others' reservations again and again, then it shuffled a few cm and husky1 stopped waiting and drove into it.
Now a robot that must clear a spot goes to the nearest free wait spot (wait_dock), and a waiting robot waits until the
other one is CLEARED_M away (tasks/parking)."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tasks.parking import parker
from tasks.parking.goal_wait import still_there
from tasks.parking.spots import choose_spot

NODES = {
    "dock": {"type": "dock", "x": -1.84, "y": 24.2},
    "wait_jackal1": {"type": "wait", "robot": "jackal1", "x": 4.04, "y": 7.29},
    "wait_dock": {"type": "wait", "x": -4.0, "y": 25.5},
}
GRAPH = SimpleNamespace(nodes=NODES)
DOCK = (-1.84, 24.2)
JACKAL_ON_DOCK = {"jackal1": (-1.82, 24.27, 0.0), "husky1": (-0.6, 20.0, 0.0)}


def test_a_robot_that_must_clear_the_dock_goes_to_the_near_spot_not_home():
    assert (
        choose_spot(GRAPH, "jackal1", JACKAL_ON_DOCK, [], set()) == "wait_jackal1"
    )  # nobody waits
    assert choose_spot(GRAPH, "jackal1", JACKAL_ON_DOCK, [], set(), near=True) == "wait_dock"
    assert (
        choose_spot(GRAPH, "jackal1", JACKAL_ON_DOCK, [], {"wait_dock"}, near=True)
        == "wait_jackal1"
    )


def test_the_waiting_robot_waits_until_the_other_has_really_left():
    shuffled = {"jackal1": (-1.84, 25.25, 0.0)}  # 1.05 m: just past HOLD_M
    assert still_there(shuffled, "husky1", DOCK, None) is None  # a new look: not on the goal
    assert (
        still_there(shuffled, "husky1", DOCK, "jackal1") == "jackal1"
    )  # still too close to drive in
    gone = {"jackal1": (-4.0, 25.5, 0.0)}
    assert still_there(gone, "husky1", DOCK, "jackal1") is None


def test_the_map_has_a_second_spot_near_the_dock_for_when_the_first_is_taken():
    """S10e: jackal1 stood on wait_dock, so mir1 went home, against husky1 on its way to the dock."""
    nodes = json.loads((Path(__file__).parents[1] / "data/topo_graph.json").read_text())["nodes"]
    poses = {"mir1": (-1.85, 24.37, 0.0), "jackal1": (-4.0, 25.5, 0.0), "husky1": (-0.9, 2.4, 0.0)}
    graph = SimpleNamespace(nodes=nodes)
    assert choose_spot(graph, "mir1", poses, [], set(), near=True) == "wait_dock_2"
    del poses["jackal1"]
    assert choose_spot(graph, "mir1", poses, [], set(), near=True) == "wait_dock"


async def _list(value):
    return value


@pytest.mark.asyncio
async def test_a_refused_drive_to_a_wait_spot_is_tried_again_only_after_a_pause(monkeypatch):
    dispatcher = SimpleNamespace(
        rosbridge_client=SimpleNamespace(poses=dict(JACKAL_ON_DOCK)),
        topo_graph=SimpleNamespace(ensure_loaded=lambda: GRAPH),
        db=SimpleNamespace(
            queued_targets=lambda r: _list([]), clear_way_requests=lambda: _list([])
        ),
    )
    park = parker.Parker(dispatcher)
    park.wanted = {"husky1": "jackal1"}  # husky1 waits for the dock
    started = []
    park._start = lambda robot, spot: started.append(spot)
    park.retry_at["jackal1"] = parker.time.monotonic() + 60  # its last try was refused
    await park.tick([{"id": "jackal1"}])
    assert started == []
    park.retry_at.clear()
    park._next = 0.0
    await park.tick([{"id": "jackal1"}])
    assert started == ["wait_dock"]


def test_a_robot_named_by_clear_way_leaves_its_own_wait_spot_for_another():
    """H12 west block: mir1 stood 0.07 m from wait_mir1, on husky1's only lane, and a CLEAR_WAY did nothing."""
    nodes = {**NODES, "wait_mir1": {"type": "wait", "robot": "mir1", "x": -0.8, "y": 4.04}}
    poses = {"mir1": (-0.73, 4.02, 0.0), "husky1": (-1.9, 4.25, 0.0)}
    graph = SimpleNamespace(nodes=nodes)
    assert choose_spot(graph, "mir1", poses, [], set()) is None  # nobody needs it gone: it stays
    assert (
        choose_spot(graph, "mir1", poses, [], set(), near=True) == "wait_dock"
    )  # wait_jackal1 is not its
    assert (
        choose_spot(graph, "mir1", poses, [], {"wait_dock"}, near=True) is None
    )  # none free: it stays
