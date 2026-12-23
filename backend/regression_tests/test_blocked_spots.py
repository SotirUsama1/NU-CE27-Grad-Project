"""Part C step 1: a spot where a robot found the way blocked, shared by the fleet in Redis."""

import math

import pytest
from test_stress_failures import BACKEND
from test_stress_failures import services as postgres_redis_services

from stores.agents.interpretation import get_planning_world_state
from stores.redis.blocked_spots import (
    SPOT_TTL_S,
    blocked_spots,
    clear_spot,
    closed_lines,
    save_spot,
)
from stores.topo import TopoGraphStore
from stores.topo.spot_lines import spot_ahead

services = postgres_redis_services
NORTH = math.pi / 2
AISLE = "lock:edge:spine_A_v-1_n1_spine_A_v-1_n2"  # the aisle ahead of a robot at n1 facing north
BEHIND = "lock:edge:spine_A_v-1_n0_spine_A_v-1_n1"  # the one it came along


@pytest.fixture
def topo():
    return TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()


@pytest.mark.asyncio
async def test_a_spot_closes_the_lines_ahead_not_the_one_behind_and_expires(services, topo):
    _, redis = services
    spot = await save_spot(redis, spot_ahead(topo, -0.54, -5.948, NORTH), "husky1", "pallet")
    try:
        assert spot["name"].startswith("spine_A_v-1")  # an aisle point, never a box
        assert AISLE in spot["lines"] and BEHIND not in spot["lines"]
        assert 0 < await redis.redis.ttl("blocked:spot:" + spot["name"]) <= SPOT_TTL_S
    finally:
        await clear_spot(redis, spot["name"])


@pytest.mark.asyncio
async def test_two_robots_spots_are_both_known_to_everyone(services, topo):
    _, redis = services
    husky = await save_spot(redis, spot_ahead(topo, -0.54, -5.948, NORTH), "husky1", "pallet")
    jackal = await save_spot(redis, spot_ahead(topo, -6.6, 14.8, NORTH), "jackal1", "fallen box")
    try:
        assert {s["robot"] for s in await blocked_spots(redis)} >= {"husky1", "jackal1"}
        closed = await closed_lines(redis)
        assert set(husky["lines"]) | set(jackal["lines"]) <= closed
        _, blocked = await get_planning_world_state(None, redis)
        assert {husky["name"], jackal["name"]} <= set(
            blocked
        )  # the planner and supervisor see both
    finally:
        await clear_spot(redis, husky["name"])
        await clear_spot(redis, jackal["name"])
    assert not await clear_spot(redis, husky["name"])  # cleared once: nothing left to clear
    assert husky["name"] not in {s["name"] for s in await blocked_spots(redis)}
