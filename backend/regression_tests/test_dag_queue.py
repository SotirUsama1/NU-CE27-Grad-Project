"""Phase 1 coverage for DAG task claims and dispatcher verification."""

import json

import httpx
import pytest
from test_stress_failures import BACKEND
from test_stress_failures import services as postgres_redis_services

from helpers.config import get_settings
from helpers.dependencies import get_db
from main import app
from stores.redis.RedisStore import CHANNEL_NAV2_FAILURE
from stores.ros.RosBridgeStore import GoalStatus
from stores.topo import TopoGraphStore
from tasks.dispatcher import Dispatcher

services = postgres_redis_services


@pytest.mark.asyncio
async def test_robot_profiles_upgrade_and_round_trip_through_api(services, monkeypatch):
    db, _ = services
    assert db.pool is not None
    # Recreate the pre-migration robot table shape in this test's scratch schema.
    await db.pool.execute("ALTER TABLE robots DROP COLUMN robot_type, DROP COLUMN capabilities")
    await db.pool.execute("INSERT INTO robots (id) VALUES ('Jackal-old'), ('legacy')")
    schema = (BACKEND / "sql/schema.sql").read_text()
    await db.pool.execute(schema)
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"X-API-Key": get_settings().AUTH_API_KEY},
    ) as client:
        registered = await client.post(
            "/robots",
            json={"robot_id": "custom", "robot_type": "jackal", "capabilities": ["INSPECT"]},
        )
        assert registered.status_code == 201
        assert registered.json()["robot_type"] == "jackal"
        assert registered.json()["capabilities"] == ["INSPECT"]

        await db.pool.execute(schema)
        updated = await client.post("/robots", json={"robot_id": "custom", "current_node": "dock"})
        assert updated.status_code == 201
        assert updated.json()["capabilities"] == ["INSPECT"]

        listing = await client.get("/robots")
        assert listing.status_code == 200
        robots = {robot["id"]: robot for robot in listing.json()}
        assert robots["Jackal-old"]["capabilities"] == ["NAVIGATE", "INSPECT", "SCOUT"]
        assert robots["legacy"]["capabilities"] == ["NAVIGATE", "TRANSPORT_HEAVY"]
        assert robots["custom"]["current_node"] == "dock"


@pytest.mark.asyncio
async def test_heterogeneous_branches_unlock_join_after_both_predecessors(services, monkeypatch):
    db, redis = services
    monkeypatch.setattr(get_settings(), "LOAD_UNLOAD_DELAY_S", 0.0)
    dispatcher = Dispatcher(db, redis)
    await db.register_robot("husky1", "box_a_037")
    await db.register_robot("jackal1", "dock")
    fleet = {robot["id"]: robot for robot in await db.list_all_robots()}
    assert fleet["husky1"]["robot_type"] == "husky"
    assert fleet["husky1"]["capabilities"] == ["NAVIGATE", "TRANSPORT_HEAVY"]
    assert fleet["jackal1"]["robot_type"] == "jackal"
    assert fleet["jackal1"]["capabilities"] == ["NAVIGATE", "INSPECT", "SCOUT"]
    mission_id = (await db.create_mission("Inspect while loading", status="PLANNED"))["id"]
    inspect = await db.create_task(
        mission_id,
        1,
        "INSPECT_ZONE",
        "dock",
        step_key="check_dock",
        required_capability="INSPECT",
        affinity_group="scout",
    )
    load, join = await db.create_tasks_batch(
        mission_id,
        [
            {
                "sequence_order": 2,
                "primitive_type": "WAIT_FOR_LOAD",
                "target_node": "box_a_037",
                "params": {"item": "box_a_037"},
                "step_key": "load_box",
                "required_capability": "TRANSPORT_HEAVY",
                "affinity_group": "cargo",
            },
            {
                "sequence_order": 3,
                "primitive_type": "REPORT_STATUS",
                "step_key": "join",
                "depends_on": ["check_dock", "load_box"],
                "affinity_group": "cargo",
            },
        ],
    )

    assert await db.claim_next_task("husky1", [load["id"]]) is None
    assert db.pool is not None
    async with db.pool.acquire() as conn, conn.transaction():
        cargo_task = await db._claim_candidate(conn, "husky1", None)
        scout_task = await db.claim_next_task("jackal1")
    assert cargo_task["id"] == load["id"]
    assert scout_task["id"] == inspect["id"]
    assert await db.claim_next_task("husky1") is None

    await dispatcher._execute_claimed_task("jackal1", scout_task, [], None, "dock")
    assert await db.claim_next_task("husky1") is None
    await dispatcher._execute_claimed_task("husky1", cargo_task, [], None, "box_a_037")
    assert await db.claim_next_task("jackal1") is None
    joined_task = await db.claim_next_task("husky1")
    assert joined_task["id"] == join["id"]
    await dispatcher._execute_claimed_task("husky1", joined_task, [], None, "box_a_037")

    scout, cargo, joined = await db.list_mission_tasks(mission_id)
    assert scout["params"] == {
        "inspection_result": "CLEAR",
        "inspected_by": "jackal1",
        "checked_node": "dock",
    }
    assert cargo["params"] == {
        "cargo_verified": True,
        "action": "WAIT_FOR_LOAD",
        "handled_by": "husky1",
        "node": "box_a_037",
        "item": "box_a_037",
    }
    assert max(scout["claimed_at"], cargo["claimed_at"]) < scout["completed_at"]
    assert max(scout["completed_at"], cargo["completed_at"]) <= joined["claimed_at"]
    assert (await db.get_mission(mission_id))["status"] == "COMPLETED"


@pytest.mark.asyncio
async def test_concurrent_claims_preserve_same_group_affinity(services):
    db, _ = services
    await db.register_robot("husky1")
    await db.register_robot("husky2")
    mission_id = (await db.create_mission("Cargo", status="PLANNED"))["id"]
    first = await db.create_task(
        mission_id, 1, "NAVIGATE_TO", "home", step_key="first", affinity_group="cargo"
    )
    second = await db.create_task(
        mission_id, 2, "NAVIGATE_TO", "dock", step_key="second", affinity_group="cargo"
    )

    assert db.pool is not None
    async with db.pool.acquire() as conn, conn.transaction():
        claimed = await db._claim_candidate(conn, "husky1", None)
        assert claimed["id"] == first["id"]
        assert await db.claim_next_task("husky2") is None

    assert await db.claim_next_task("husky2") is None
    assert (await db.claim_next_task("husky1"))["id"] == second["id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("blockage", ["quarantine", "edge", "sim"])
async def test_blocked_inspection_records_recoverable_failure(services, blockage):
    db, redis = services
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    edge = topo.neighbors("dock")[0]["key"]
    dispatcher = Dispatcher(db, redis, topo, excluded_edges={edge} if blockage == "edge" else set())
    await db.register_robot("jackal1", "dock")
    mission_id = (await db.create_mission("Check dock", status="PLANNED"))["id"]
    await db.create_task(mission_id, 1, "INSPECT_ZONE", "dock", step_key="inspect")
    task = await db.claim_next_task("jackal1")
    assert task is not None
    assert redis.redis is not None

    try:
        if blockage == "quarantine":
            await redis.set_quarantine("dock", [edge])
        elif blockage == "sim":
            await redis.redis.set("sim:zone_blocked:dock", 1)
        async with redis.redis.pubsub() as subscriber:
            await subscriber.subscribe(CHANNEL_NAV2_FAILURE)
            await subscriber.get_message(timeout=2)
            await dispatcher._execute_claimed_task("jackal1", task, [], None, "dock")
            message = await subscriber.get_message(ignore_subscribe_messages=True, timeout=2)
            assert message is not None
    finally:
        if blockage == "quarantine":
            await redis.clear_quarantine("dock", [edge])
        elif blockage == "sim":
            await redis.redis.delete("sim:zone_blocked:dock")

    [failure] = await db.list_pending_failures()
    assert json.loads(message["data"]) == failure
    assert failure["status"] == GoalStatus.STATUS_ABORTED
    assert failure["step_key"] == "inspect"
    assert failure["values"] == {
        "inspection_result": "BLOCKED",
        "node_id": "dock",
        "reason": "Zone is blocked or quarantined",
    }
    assert (await db.get_task(task["id"]))["status"] == "FAILED"
    assert (await db.get_mission(mission_id))["status"] == "PLANNED"


@pytest.mark.asyncio
async def test_last_cargo_primitive_completes_mission_with_canceled_step(services, monkeypatch):
    db, redis = services
    monkeypatch.setattr(get_settings(), "LOAD_UNLOAD_DELAY_S", 0.0)
    await db.register_robot("husky1", "dock")
    mission_id = (await db.create_mission("Unload at dock", status="PLANNED"))["id"]
    obsolete = await db.create_task(mission_id, 1, "REPORT_STATUS", step_key="obsolete")
    await db.update_task_status(obsolete["id"], "CANCELED")
    await db.create_task(mission_id, 2, "WAIT_FOR_UNLOAD", "dock", step_key="unload")
    task = await db.claim_next_task("husky1")
    assert task is not None
    await Dispatcher(db, redis)._execute_claimed_task("husky1", task, [], None, "dock")
    assert (await db.get_mission(mission_id))["status"] == "COMPLETED"
