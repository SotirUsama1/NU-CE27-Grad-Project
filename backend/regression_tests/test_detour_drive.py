"""Part C step 4: a detour is driven as one Nav2 path through its via points, and a drive whose straight path
crosses a saved blocked spot goes round it without a supervisor call."""

import asyncio
import math
import time
from types import SimpleNamespace

import pytest
from test_path_watch import OTHER, RESERVED, Bridge, settle, stops
from test_reroute import TOPO, fleet
from test_stress_failures import services as postgres_redis_services

from stores.redis.blocked_spots import clear_spot, save_spot
from stores.ros import path_watch
from stores.topo.spot_lines import spot_ahead
from tasks.detour_registry import clear_detour, detour_of, set_detour
from tasks.path_request import request_path

services = postgres_redis_services


def drive():
    return SimpleNamespace(
        robot_id="husky1", deadline=time.monotonic() + 60, cancel_requested=asyncio.Event()
    )


@pytest.mark.asyncio
async def test_a_detour_is_driven_as_one_path_through_its_via_points(services):
    _, redis = services
    calls = []
    run = drive()
    set_detour(run, {"via": [[1.0, 2.0], [3.0, 4.0]], "robot": "husky1"})
    await request_path(fleet(redis, calls), run, "staging")
    # progress is measured along Nav2's path (its end left out); the via points stay for a replan
    assert detour_of(run)["track"] == [[7.4, 14.8]] and len(detour_of(run)["via"]) == 2
    clear_detour(run)
    # planned from mir1's place: not for husky1
    set_detour(run, {"via": [[1.0, 2.0]], "robot": "mir1"})
    await request_path(fleet(redis, calls), run, "staging")
    assert [(c[1], len(c[2].get("goals", [1]))) for c in calls] == [
        ("compute_path_through_poses", 3),
        ("compute_path_to_pose", 1),
    ]


@pytest.mark.asyncio
async def test_a_straight_path_through_a_saved_spot_goes_round_it(services):
    _, redis = services
    calls, run = [], drive()
    spot = await save_spot(redis, spot_ahead(TOPO, 7.56, 17.4, math.pi / 2), "jackal1", "pallet")
    try:  # husky1's straight path to staging runs north beside zone D, past jackal1's spot
        await request_path(fleet(redis, calls, (spot["x"], spot["y"])), run, "staging")
        names = [c[1] for c in calls]  # every way's path still crosses it here: each way is tried
        assert names[0] == "compute_path_to_pose" and len(names) > 2
        assert set(names[1:]) == {"compute_path_through_poses"}
        assert detour_of(run)["label"] == "auto" and detour_of(run)["spot"] == spot["name"]
    finally:
        clear_detour(run)
        await clear_spot(redis, spot["name"])


@pytest.mark.asyncio
async def test_a_detour_is_kept_to_the_end_with_the_setting_off_and_is_path_valid_saying_no(
    monkeypatch,
):
    settle(monkeypatch, keep=False)  # Nav2's straight route always leaves a detour's corridor
    path_watch.keep_while_free(RESERVED)
    bridge = Bridge(OTHER, False)  # and is_path_valid called every detour blocked (H12 west block)
    assert await stops(bridge) is False and not bridge.checked
    assert await stops(Bridge(OTHER, True)) is True  # the same path, not a detour: stopped
