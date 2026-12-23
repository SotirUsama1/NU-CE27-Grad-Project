"""Through the database: a WAIT holds the step back until its time, a CLEAR_WAY is a request the parking reads,
and the queries the parking and the report use (docs/plans/PLAN.md group 3)."""

import json
import time

import pytest
from test_c2b_followup import FixtureLLM, cargo, run_step, submit
from test_stress_failures import services as postgres_redis_services

services = postgres_redis_services


@pytest.mark.asyncio
async def test_wait_and_clear_way_through_the_database(services, monkeypatch):
    db, _ = services
    steps = cargo("box_a_037", group="g1", prefix="a_")
    llm = FixtureLLM(json.dumps({"mission_summary": "Move a box", "steps": steps}))
    result, _, dispatcher = await submit(
        services,
        monkeypatch,
        "Move box A-037 to zone A.",
        llm=llm,
        abort={("husky1", "box_a_037"): "x"},
    )
    await run_step(db, dispatcher, "a_pick", "husky1")
    [event] = await db.list_pending_failures()
    assert await db.resolve_task_failure(event, "RETRY", {"wait_until": time.time() + 60})
    assert await db.claim_next_task("husky1") is None  # held back by WAIT
    async with db.pool.acquire() as conn:
        await conn.execute("UPDATE tasks SET params = params || '{\"wait_until\": 0}'::jsonb")
    task = await db.claim_next_task("husky1")
    assert task["step_key"] == "a_pick"
    assert await db.claimed_steps() == {"husky1": "a_pick to box_a_037"}
    assert await db.queued_targets("husky1") == ["zone_a"]  # its group's drive still to come
    assert await db.queued_targets("mir1") == []
    await db.unclaim_task(task["id"])
    async with db.pool.acquire() as conn:
        await conn.execute(
            'UPDATE tasks SET params = params || \'{"clear_way": "jackal1", "clear_for": "husky1"}\'::jsonb'
        )
    assert await db.clear_way_requests() == ["jackal1"]
    assert await db.clear_way_for() == {
        "jackal1": "husky1"
    }  # whose way it clears (parking/clear_spot.py)
    assert (await db.get_mission(result["mission_id"]))["status"] != "ESCALATED"
