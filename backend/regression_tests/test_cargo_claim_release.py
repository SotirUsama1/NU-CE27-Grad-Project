"""C7 US1: what ends a robot's trip and frees it for another box (plan D1, D3): a retry, a box parked on a
free spot, a closed mission."""

import pytest
from cargo_trips import LOAD, NAV, UNLOAD, interleaved, mission, run, step, trip
from test_stress_failures import services as postgres_redis_services

services = postgres_redis_services


@pytest.mark.asyncio
async def test_a_retried_task_goes_back_to_its_robot_and_the_other_box_waits(services):
    db, _ = services
    await db.register_robot("husky2", "dock")
    _, rows = await mission(db, interleaved("box_a_037", "box_d_006"))
    assert await run(db, "husky2") == "box_a_037_go"
    load = await db.claim_next_task("husky2")
    assert load["step_key"] == "box_a_037_load"
    # what a supervisory RETRY leaves behind (task_failures.resolve_task_failure): PENDING, no robot
    assert db.pool is not None
    await db.pool.execute(
        "UPDATE tasks SET status = 'PENDING', assigned_robot_id = NULL WHERE id = $1", load["id"]
    )
    assert (await db.claim_next_task("husky2"))["id"] == rows["box_a_037_load"]["id"]


@pytest.mark.asyncio
async def test_a_box_parked_on_a_free_spot_frees_the_robot(services):
    db, _ = services
    await db.register_robot("husky2", "dock")
    park = trip("box_a_037", (1, 2, 3, 4), spot="box_x_001")
    g = "cargo_box_a_037"
    resume = [
        step(9, "box_a_037_go3", NAV, "box_x_001", g, ["box_a_037_unload", "box_d_006_unload"]),
        step(10, "box_a_037_load2", LOAD, "box_x_001", g, ["box_a_037_go3"]),
        step(11, "box_a_037_go4", NAV, "box_d_006", g, ["box_a_037_load2"]),
        step(12, "box_a_037_unload2", UNLOAD, "box_d_006", g, ["box_a_037_go4"]),
    ]
    await mission(db, park + trip("box_d_006", (5, 6, 7, 8)) + resume)
    order = [await run(db, "husky2") for _ in range(12)]
    assert order[3:6] == ["box_a_037_unload", "box_d_006_go", "box_d_006_load"]
    assert order[-1] == "box_a_037_unload2"


@pytest.mark.asyncio
async def test_a_closed_mission_frees_the_robot(services):
    db, _ = services
    await db.register_robot("husky2", "dock")
    first, _ = await mission(db, trip("box_a_037", (1, 2, 3, 4)))
    assert await run(db, "husky2") == "box_a_037_go"
    await mission(db, trip("box_d_006", (1, 2, 3, 4)))
    assert db.pool is not None
    await db.pool.execute("UPDATE tasks SET status = 'CANCELED' WHERE mission_id = $1", first)
    await db.pool.execute("UPDATE missions SET status = 'CANCELED' WHERE id = $1", first)
    assert await run(db, "husky2") == "box_d_006_go"
