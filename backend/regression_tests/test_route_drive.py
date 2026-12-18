"""S10c of 2026-12-15 (tasks/route_drive.py, goal_wait.py): the dock is free once the robot that left it is clear of
it, a robot standing on the dock has arrived, and waiting for a robot that works there is no failed drive."""

import asyncio
from types import SimpleNamespace

import pytest

from stores.ros.RosBridgeStore import GoalStatus, NavigationResult, SegmentLease
from stores.topo.path_reservations import PathReservations
from tasks import route_drive
from tasks.dispatcher import TaskExecution
from tasks.parking import Parker, goal_wait

NODES = {
    "dock": {"type": "dock", "x": 0.0, "y": 0.0},
    "far": {"type": "wait", "x": 20.0, "y": 0.0},
    "box": {"type": "box", "x": 20.0, "y": 0.0},
}
GRAPH = SimpleNamespace(nodes=NODES, edges=[])
DOCK_CELL = "lock:cell:0:0"


def route():
    poses = [
        {"header": {"frame_id": "map"}, "pose": {"position": {"x": x / 2, "y": 0.0}}}
        for x in range(41)
    ]
    return {"header": {"frame_id": "map"}, "poses": poses}


def setup(target, monkeypatch, drive):
    monkeypatch.setattr(route_drive, "TICK_S", 0.001)
    monkeypatch.setattr(route_drive, "FREE_EVERY", 1)
    released, reservations = [], PathReservations(GRAPH)

    async def release(robot, edges, node, via):
        assert node is None
        released.extend([*edges, *via])

    bridge = SimpleNamespace(poses={"mir1": (0.0, 0.0, 0.0)}, path_action=drive)
    d = SimpleNamespace(
        rosbridge_client=bridge,
        topo_graph=SimpleNamespace(ensure_loaded=lambda: GRAPH),
        _path_reservations=reservations,
        redis=SimpleNamespace(release_segment_lock=release),
    )
    keys, via = reservations.segments(route(), (20.0, 0.0))
    run = TaskExecution("m", "mir1", SegmentLease("mir1", keys, target, tuple(via)))
    return bridge, run, released, route_drive.RouteDrive(d, run, target, (20.0, 0.0), route())


@pytest.mark.asyncio
async def test_the_route_is_freed_behind_the_robot_and_kept_around_and_ahead(monkeypatch):
    async def drive(*args):
        for x in (1.0, 2.0, 3.0, 4.0, 5.0, 6.0):
            bridge.poses["mir1"] = (x, 0.1, 0.0)
            await asyncio.sleep(0.03)
        return NavigationResult("g", "follow_path", GoalStatus.STATUS_SUCCEEDED, True)

    bridge, run, released, route_run = setup("box", monkeypatch, drive)
    before = set(run.lease.edge_keys)
    assert (await route_run.run(9)).success
    assert DOCK_CELL in released and "dock" in released
    assert not set(released) & set(run.lease.edge_keys)
    assert set(released) | set(run.lease.edge_keys) == before | {"dock"}
    assert {"lock:cell:8:0", "lock:cell:12:0", "lock:cell:39:0"} <= set(run.lease.edge_keys)


@pytest.mark.parametrize(("target", "ends"), [("far", True), ("box", False)])
@pytest.mark.asyncio
async def test_on_a_wait_spot_or_dock_any_heading_will_do(monkeypatch, target, ends):
    async def drive(*args):
        bridge.poses["mir1"] = (19.9, 0.1, 2.5)
        stop = args[5]
        try:
            await asyncio.wait_for(stop.wait(), 0.2)
        except TimeoutError:
            return NavigationResult("g", "follow_path", GoalStatus.STATUS_ABORTED, False)
        return NavigationResult("g", "follow_path", GoalStatus.STATUS_CANCELED, False)

    bridge, _, _, route_run = setup(target, monkeypatch, drive)
    assert (await route_run.run(9)).success is ends


@pytest.mark.asyncio
async def test_a_robot_at_work_on_the_goal_is_waited_for(monkeypatch):
    monkeypatch.setattr(goal_wait, "SPOT_WAIT_S", 0.02)
    runs = {"t": SimpleNamespace(robot_id="mir1")}
    bridge = SimpleNamespace(poses={"mir1": (0.1, 0.0, 0.0)}, node_xy=lambda t: (0.0, 0.0))
    topo = SimpleNamespace(ensure_loaded=lambda: GRAPH)
    park = Parker(SimpleNamespace(rosbridge_client=bridge, _executions=runs, topo_graph=topo))
    waiting = asyncio.create_task(
        goal_wait.wait_for_goal(park, TaskExecution("m", "h", None), "dock")
    )
    await asyncio.sleep(1.2)  # it looks once a second
    assert not waiting.done()
    runs.clear()  # idle and still there: now it counts
    assert (await asyncio.wait_for(waiting, 3)).aborted
