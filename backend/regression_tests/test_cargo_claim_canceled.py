"""H01 (2026-12-16, Gazebo): husky1 held A-037, its unload was canceled because the other box of the swap could not
be picked, and it was sent to pick A-042 with A-037 still in the gripper (models/cargo_busy_sql.py)."""

import pytest
from cargo_trips import mission, run, trip
from test_stress_failures import services as postgres_redis_services

services = postgres_redis_services
ONE, TWO = "box_a_037", "box_a_042"


async def cancel(db, mission_id, *keys):
    async with db._require_pool().acquire() as conn:
        await conn.execute(
            "UPDATE tasks SET status = 'CANCELED' WHERE mission_id = $1 AND step_key = ANY($2::text[])",
            mission_id,
            list(keys),
        )


async def two_trips(db):
    await db.register_robot("husky1", "dock")
    await db.register_robot("husky2", "dock")
    return (await mission(db, trip(ONE, (1, 2, 3, 4)) + trip(TWO, (5, 6, 7, 8))))[0]


@pytest.mark.asyncio
async def test_a_robot_still_holding_a_box_takes_no_other_when_its_unload_is_canceled(services):
    db, _ = services
    mission_id = await two_trips(db)
    assert [await run(db, "husky1") for _ in range(2)] == [f"{ONE}_go", f"{ONE}_load"]
    await cancel(db, mission_id, f"{ONE}_go2", f"{ONE}_unload")
    assert await run(db, "husky1") is None
    assert await run(db, "husky2") == f"{TWO}_go"  # a free robot takes it


@pytest.mark.asyncio
async def test_a_robot_that_had_not_loaded_yet_is_free_when_its_trip_is_canceled(services):
    db, _ = services
    mission_id = await two_trips(db)
    assert await run(db, "husky1") == f"{ONE}_go"
    await cancel(db, mission_id, f"{ONE}_load", f"{ONE}_go2", f"{ONE}_unload")
    assert await run(db, "husky1") == f"{TWO}_go"


@pytest.mark.asyncio
async def test_a_robot_is_free_again_once_the_box_is_put_down(services):
    db, _ = services
    mission_id = await two_trips(db)
    assert [await run(db, "husky1") for _ in range(4)][-1] == f"{ONE}_unload"
    await cancel(db, mission_id, f"{TWO}_unload")
    assert await run(db, "husky1") == f"{TWO}_go"
