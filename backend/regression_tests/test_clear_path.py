"""A route is not reserved through an idle robot: it is asked to leave first (tasks/parking/clear_path.py). S10 of
2026-12-15: mir1 reserved its way to D-006 over the dock, where jackal1 stood idle and then could never leave."""

from types import SimpleNamespace

import pytest

from tasks.parking import clear_path, parker
from tasks.parking.clear_path import in_the_way

NODES = {
    "dock": {"type": "dock", "x": -1.84, "y": 24.2},
    "wait_dock": {"type": "wait", "x": -4.0, "y": 25.5},
    "wait_jackal1": {"type": "wait", "robot": "jackal1", "x": 4.04, "y": 7.29},
}
OVER_THE_DOCK = [
    "lock:cell:-4:48",
    "lock:cell:-5:47",
]  # the cell jackal1 stands in, and one beside it


async def none(*_):
    return []


@pytest.fixture
def park():
    poses = {"mir1": (-1.2, 17.6, 1.5), "jackal1": (-1.77, 24.22, 1.9)}
    graph = SimpleNamespace(nodes=NODES)
    return parker.Parker(
        SimpleNamespace(
            rosbridge_client=SimpleNamespace(poses=poses),
            topo_graph=SimpleNamespace(ensure_loaded=lambda: graph),
            db=SimpleNamespace(queued_targets=none, clear_way_requests=none),
            _executions={},
        )
    )


@pytest.mark.asyncio
async def test_an_idle_robot_on_the_route_is_sent_to_the_near_spot_before_the_route_is_reserved(
    park,
):
    started = []
    park._start = lambda robot, spot: started.append((robot, spot))
    assert in_the_way(park, "mir1", OVER_THE_DOCK)
    await park.tick([{"id": "jackal1"}])
    assert started == [("jackal1", "wait_dock")]
    park.poses()["jackal1"] = (-4.0, 25.5, 0.0)  # it has left
    assert not in_the_way(park, "mir1", [*OVER_THE_DOCK, "lock:cell:-8:51"])  # parked: left alone


def test_a_working_robot_one_beside_the_route_and_one_that_never_leaves_do_not_block(
    park, monkeypatch
):
    assert not in_the_way(park, "mir1", ["lock:cell:0:0"])
    park.d._executions["t1"] = SimpleNamespace(robot_id="jackal1")
    assert not in_the_way(park, "mir1", OVER_THE_DOCK)  # its own reservation counts, not this rule
    park.d._executions.clear()
    assert in_the_way(park, "mir1", OVER_THE_DOCK)
    monkeypatch.setattr(clear_path, "GIVE_UP_S", 0.0)
    assert not in_the_way(park, "mir1", OVER_THE_DOCK)
