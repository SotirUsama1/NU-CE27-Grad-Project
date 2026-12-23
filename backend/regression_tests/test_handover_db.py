"""Part D through the database: husky1's drive with A-037 fails, the HANDOVER puts the box back on a shelf spot,
mir1 picks it up there and delivers it, the next box's steps (which wait for A-037's unload) go on, and the
mission completes with the failed row left behind."""

import json
from types import SimpleNamespace

import pytest
from test_c2b_followup import FixtureLLM, cargo, run_step, submit, tasks_of
from test_stress_failures import services as postgres_redis_services

from stores.agents.handover import handover_outcome
from stores.agents.interpretation.world_state import get_planning_world_state
from stores.redis.RedisStore import CHANNEL_NAV2_FAILURE

services = postgres_redis_services


@pytest.mark.asyncio
async def test_a_box_is_handed_over_and_the_mission_completes(services, monkeypatch):
    db, _ = services
    steps = cargo("box_a_037", group="g1", prefix="a_")
    steps += cargo("box_a_042", group="g2", prefix="b_", after=["a_unload"])
    answer = {"decision": "HANDOVER", "reason": "no way round", "patch": None}
    llm = FixtureLLM(
        json.dumps({"mission_summary": "Move two boxes", "steps": steps}), json.dumps(answer)
    )
    abort = {("husky1", "zone_a"): "no progress"}
    result, worker, dispatcher = await submit(
        services, monkeypatch, "Move A-037 then A-042 to zone A.", llm=llm, abort=abort
    )
    mission = result["mission_id"]
    for key in ("a_pick", "a_load", "a_drive"):
        await run_step(db, dispatcher, key, "husky1")
    [event] = await db.list_pending_failures()
    outcome = await worker.handle_message({"channel": CHANNEL_NAV2_FAILURE, "data": event})
    assert outcome["decision"] == "PATCH_DAG" and outcome["status"] == "PLANNED"
    assert "box_a_037 at box_a_037" in outcome["decision_reason"]  # back on its own spot
    by_key = await tasks_of(db, mission)
    assert (
        by_key["a_drive~handed"]["status"] == "FAILED"
        and by_key["a_unload~handed"]["status"] == "CANCELED"
    )
    assert (
        by_key["a_unload"]["affinity_group"] == "g1~ho"
        and by_key["a_unload"]["status"] == "PENDING"
    )
    assert (await db.get_robot("husky1"))["status"] == "IDLE"

    await run_step(db, dispatcher, "a_drive~ho", "husky1")  # back to the shelf spot
    await run_step(db, dispatcher, "a_unload~ho", "husky1")  # the box onto it
    for key in ("g1~ho_go", "g1~ho_load", "a_drive", "a_unload"):  # mir1 finishes the delivery
        await run_step(db, dispatcher, key, "mir1")
    for key in ("b_pick", "b_load", "b_drive", "b_unload"):  # waited for a_unload, now done by mir1
        await run_step(db, dispatcher, key, "mir1")
    by_key = await tasks_of(db, mission)
    assert by_key["a_unload"]["assigned_robot_id"] == "mir1"
    assert by_key["a_unload"]["params"]["handed_from"] == "husky1"
    assert (await db.get_mission(mission))["status"] == "COMPLETED"


@pytest.mark.asyncio
async def test_no_handover_without_a_box_on_the_robot(services, monkeypatch):
    db, _ = services
    steps = cargo("box_a_037", group="g1", prefix="a_")
    llm = FixtureLLM(json.dumps({"mission_summary": "Move a box", "steps": steps}))
    abort = {("husky1", "box_a_037"): "no progress"}
    result, _, dispatcher = await submit(
        services, monkeypatch, "Move A-037 to zone A.", llm=llm, abort=abort
    )
    await run_step(db, dispatcher, "a_pick", "husky1")  # fails before the load
    [event] = await db.list_pending_failures()
    fleet, _ = await get_planning_world_state(db, None)
    tasks = await db.list_mission_tasks(result["mission_id"])
    outcome, errors = await handover_outcome(
        db, None, SimpleNamespace(reason="x"), tasks, event, fleet, []
    )
    assert outcome is None and "has loaded no box" in errors[0]
