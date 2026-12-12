"""C7 US1: one box per robot. A robot with an open trip in one cargo group claims no task of another cargo group
(plan D1, D2; models/cargo_busy_sql.py). Who takes what, and in which order."""

import pytest
from cargo_trips import NAV, interleaved, mission, run, step, trip
from test_stress_failures import services as postgres_redis_services

services = postgres_redis_services


@pytest.mark.asyncio
async def test_one_carrier_finishes_its_box_before_the_next(services):
    db, _ = services
    await db.register_robot("husky2", "dock")
    await mission(db, interleaved("box_a_037", "box_d_006"))
    order = [await run(db, "husky2") for _ in range(9)]
    assert order == [
        "box_a_037_go", "box_a_037_load", "box_a_037_go2", "box_a_037_unload",
        "box_d_006_go", "box_d_006_load", "box_d_006_go2", "box_d_006_unload", None,
    ]  # fmt: skip


@pytest.mark.asyncio
async def test_two_carriers_take_a_box_each(services):
    db, _ = services
    await db.register_robot("husky1", "dock")
    await db.register_robot("husky2", "dock")
    await mission(db, interleaved("box_a_037", "box_d_006"))
    assert await run(db, "husky1") == "box_a_037_go"
    assert await run(db, "husky2") == "box_d_006_go"
    assert await run(db, "husky1") == "box_a_037_load"
    assert await run(db, "husky2") == "box_d_006_load"


@pytest.mark.asyncio
async def test_inspection_groups_neither_block_nor_are_blocked(services):
    db, _ = services
    await db.register_robot("husky2", "dock")
    scout = [
        step(1, "look_go", NAV, "dock", "inspect_look", capability=None),
        step(3, "look_end", "REPORT_STATUS", "dock", "inspect_look", ["look_go"], None),
    ]
    await mission(db, scout + trip("box_a_037", (2, 4, 5, 6)))
    assert await run(db, "husky2") == "look_go"  # an open inspection group does not make it busy
    assert await run(db, "husky2") == "box_a_037_go"
    assert (
        await run(db, "husky2") == "look_end"
    )  # busy with a box, it may still finish the inspection
