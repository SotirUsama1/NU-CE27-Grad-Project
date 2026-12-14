"""An escalation through the database stops only its group; the rest goes on and the mission ends ESCALATED
(models/failure_scope.py, PLAN.md #14; S9b 2026-12-14: husky1 held D-006 for the dock and was stopped)."""

import json

import pytest
from test_c2b_followup import FixtureLLM, cargo, run_step, submit, tasks_of
from test_stress_failures import services as postgres_redis_services

services = postgres_redis_services


@pytest.mark.asyncio
async def test_the_rest_goes_on_and_the_mission_ends_escalated(services, monkeypatch):
    db, _ = services
    steps = cargo("box_a_037", group="g1", prefix="a_") + cargo(
        "box_d_006", group="g2", prefix="d_"
    )
    llm = FixtureLLM(json.dumps({"mission_summary": "Move two boxes", "steps": steps}))
    result, _, dispatcher = await submit(
        services,
        monkeypatch,
        "Move box A-037 and box D-006 to zone A.",
        llm=llm,
        abort={("husky1", "box_a_037"): "Robot motor fault"},
    )
    mission_id = result["mission_id"]
    await run_step(db, dispatcher, "a_pick", "husky1")
    [event] = await db.list_pending_failures()
    assert await db.resolve_task_failure(event, "ESCALATE")
    rows = await tasks_of(db, mission_id)
    assert {rows[k]["status"] for k in ("a_load", "a_drive", "a_unload")} == {"CANCELED"}
    assert (await db.get_mission(mission_id))["status"] != "ESCALATED"
    for key in ("d_pick", "d_load", "d_drive", "d_unload"):
        await run_step(db, dispatcher, key, "mir1")
    assert (await db.get_mission(mission_id))["status"] == "ESCALATED"
