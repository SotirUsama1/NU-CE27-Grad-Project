"""Part C: a detour's via point Nav2 cannot reach is dropped, and a detour path that passes a saved blocked
spot is refused (H12 2026-12-22: Nav2 could not plan to the map point (4.58, 19.45))."""

from types import SimpleNamespace

import pytest
from test_reroute import TASK, fleet
from test_stress_failures import services as postgres_redis_services

from stores.redis.blocked_spots import clear_spot, save_spot
from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from tasks.detour_offer import add_detours
from tasks.detour_path import crossed, detour_path

services = postgres_redis_services
GOAL = {"position": {"x": 9.0, "y": 0.0}}
WALL = (4.58, 19.45)  # a via point inside Nav2's costmap


def nav2(calls, through=(0.0, 0.0)):
    async def ask(name, args):
        goals = args.get("goals") or [args["goal"]]
        points = [(g["pose"]["position"]["x"], g["pose"]["position"]["y"]) for g in goals[:-1]]
        if name == "compute_path_to_pose":
            points = [(goals[0]["pose"]["position"]["x"], goals[0]["pose"]["position"]["y"])]
        calls.append((name, points))
        ok = WALL not in points
        poses = [{"pose": {"position": {"x": x, "y": y}}} for x, y in ((0.0, 0.0), through)]
        status = GoalStatus.STATUS_SUCCEEDED if ok else GoalStatus.STATUS_ABORTED
        return NavigationResult("g", name, status, ok, {"path": {"poses": poses}} if ok else {})

    return ask


@pytest.mark.asyncio
async def test_a_via_point_nav2_cannot_reach_is_dropped():
    calls = []
    plan = await detour_path(nav2(calls), None, [[1.0, 1.0], list(WALL)], (2.0, 2.0), GOAL)
    assert plan.success
    assert [c[0] for c in calls] == [
        "compute_path_through_poses",
        "compute_path_to_pose",
        "compute_path_to_pose",
        "compute_path_through_poses",
    ]
    assert calls[0][1] == [(1.0, 1.0), WALL] and calls[-1][1] == [(1.0, 1.0)]  # wall dropped


@pytest.mark.asyncio
async def test_a_detour_path_through_a_saved_spot_is_refused(services):
    _, redis = services
    spot = {"name": "spine_test", "x": 5.0, "y": 5.0, "lines": []}
    await save_spot(redis, spot, "jackal1", "pallet")
    try:
        plan = await detour_path(nav2([], (5.2, 5.1)), redis, [[1.0, 1.0]], (2.0, 2.0), GOAL)
        assert not plan.success and plan.aborted
        assert "spine_test" in plan.values["error"]
        assert (await detour_path(nav2([]), redis, [[1.0, 1.0]], (2.0, 2.0), GOAL)).success
    finally:
        await clear_spot(redis, "spine_test")


@pytest.mark.asyncio
async def test_a_way_nav2_drives_through_the_spot_is_not_offered(services):
    _, redis = services
    first = {"values": {}}
    await add_detours(fleet(redis), "husky1", TASK, first)
    at = first["values"]["detours"]["spot"]["at"]
    lost = {"values": {}}  # now every Nav2 path goes through the spot
    await add_detours(fleet(redis, crossing=at), "husky1", TASK, lost)
    detours = lost["values"]["detours"]
    assert detours["ways"] == [] and "Nav2 cannot drive any way round" in detours["none_because"]

    calls = []  # a robot on the spot: no way round it is searched with Nav2 (west run 5: mir1 parked there)
    dispatcher = fleet(redis, calls)
    dispatcher.rosbridge_client.poses["mir1"] = (at[0] + 0.5, at[1], 0.0)
    await add_detours(dispatcher, "husky1", TASK, parked := {"values": {}})
    detours = parked["values"]["detours"]
    assert detours["spot"]["robot"] == "mir1" and detours["ways"] == [] and calls == []


def test_a_path_that_starts_by_the_spot_and_leaves_it_does_not_pass_it():
    spot = {"name": "s", "x": 1.0, "y": 0.0}
    plan = SimpleNamespace(
        values={"path": {"poses": [pose(0.0, 0.0), pose(-0.5, 0.3), pose(-3, 0)]}}
    )
    assert crossed([spot], plan) == []
    plan.values["path"]["poses"].insert(1, pose(0.8, 0.1))  # on into it
    assert crossed([spot], plan) == ["s"]


def pose(x, y):
    return {"pose": {"position": {"x": x, "y": y}}}
