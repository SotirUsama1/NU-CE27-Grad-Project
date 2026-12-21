"""The camera picture through the database and Redis (tasks/obstacle_picture.py): a drive that failed for good gets
its picture as a PNG file and in Redis; the failure names both; an escalated task keeps them for the human."""

import json
from pathlib import Path

import pytest
from test_drive_recovery import aborted
from test_stress_failures import services as postgres_redis_services

from benchmarks.sim_picker import SimPicker
from helpers.config import get_settings
from stores.agents.picture_prompt import load_picture
from stores.agents.side_effects import hold_robot_for_human
from tasks import obstacle_picture
from tasks.dispatcher import Dispatcher

services = postgres_redis_services
PNG = b"\x89PNG\r\n\x1a\nfake"


@pytest.mark.asyncio
async def test_an_escalated_task_keeps_the_picture(services, monkeypatch, tmp_path):
    db, redis = services
    monkeypatch.setattr(get_settings(), "LOAD_UNLOAD_DELAY_S", 0.0)
    monkeypatch.setattr(get_settings(), "CAMERA_PICTURE_DIR", str(tmp_path))
    dispatcher = Dispatcher(db, redis, picker=SimPicker())

    async def stall(*_args, **_kwargs):
        return aborted(reason="Failed to make progress")

    async def take(url, robot, timeout_s):
        return PNG

    monkeypatch.setattr(dispatcher, "_run_primitive", stall)
    monkeypatch.setattr(obstacle_picture, "take_picture", take)
    await db.register_robot("jackal1", "dock")
    mission_id = (await db.create_mission("stall", status="PLANNED"))["id"]
    # failed once before, so this failure is a last resort although SimPicker's unstick gets the robot out
    await db.create_task(
        mission_id, 1, "NAVIGATE_TO", "box_a_009", step_key="go", params={"attempts": 1}
    )
    task = await db.claim_next_task("jackal1")
    await dispatcher._execute_claimed_task("jackal1", task, [], None, "dock")
    (failure,) = await db.list_pending_failures()  # what the worker reads
    failure = json.loads(failure) if isinstance(failure, str) else failure
    camera = failure["values"]["camera"]
    assert Path(camera["file"]).read_bytes() == PNG and Path(camera["file"]).parent == tmp_path
    assert mission_id[:8] in camera["file"] and "_jackal1_go_" in camera["file"]
    assert await load_picture(redis, camera["picture"]) == "iVBORw0KGgpmYWtl"

    await hold_robot_for_human(db, failure)
    escalated = await db.get_task(task["id"])
    params = (
        escalated["params"]
        if isinstance(escalated["params"], dict)
        else json.loads(escalated["params"])
    )
    assert escalated["status"] == "FAILED" and params["camera"] == camera
    assert "navigation_failure" not in params


def test_an_unwritable_folder_is_no_file(monkeypatch, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    monkeypatch.setattr(get_settings(), "CAMERA_PICTURE_DIR", str(blocker / "pictures"))
    assert obstacle_picture.save_file(PNG, "husky1", {"mission_id": "m1"}, "abcdef") is None
