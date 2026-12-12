"""C7 US3 through the database: the failure the dispatcher records, and the worker reads, carries the recovery."""

import json

import pytest
from test_drive_recovery import aborted
from test_stress_failures import services as postgres_redis_services

from benchmarks.sim_picker import SimPicker
from helpers.config import get_settings
from tasks.dispatcher import Dispatcher

services = postgres_redis_services


@pytest.mark.asyncio
async def test_the_recorded_failure_carries_the_recovery(services, monkeypatch):
    db, redis = services
    monkeypatch.setattr(get_settings(), "LOAD_UNLOAD_DELAY_S", 0.0)
    dispatcher = Dispatcher(db, redis, picker=SimPicker())

    async def stall(*_args, **_kwargs):
        return aborted(reason="Failed to make progress")

    monkeypatch.setattr(dispatcher, "_run_primitive", stall)
    await db.register_robot("jackal1", "dock")
    mission_id = (await db.create_mission("stall", status="PLANNED"))["id"]
    await db.create_task(mission_id, 1, "NAVIGATE_TO", "box_a_009", step_key="go")
    task = await db.claim_next_task("jackal1")
    await dispatcher._execute_claimed_task("jackal1", task, [], None, "dock")
    (failure,) = await db.list_pending_failures()  # what the worker reads
    failure = json.loads(failure) if isinstance(failure, str) else failure
    assert failure["task_id"] == task["id"]
    assert failure["values"]["recovery"]["success"] is True
