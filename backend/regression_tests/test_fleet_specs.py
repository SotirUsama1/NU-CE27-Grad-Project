"""Verify attribute-based fleet selection through PostgreSQL and the validator."""

import httpx
import pytest
from test_stress_failures import BACKEND
from test_stress_failures import services as postgres_redis_services

from helpers.config import get_settings
from helpers.dependencies import get_db
from main import app
from stores.agents.interpretation import PlannedMissionDAG
from stores.agents.validator import validate_dag
from stores.topo import TopoGraphStore

services = postgres_redis_services


@pytest.mark.asyncio
async def test_heavy_payload_skips_jackal_and_robot_specs_round_trip(services, monkeypatch):
    db, _ = services
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"X-API-Key": get_settings().AUTH_API_KEY},
    ) as client:
        # robots outside data/fleet_specs.json get the generic per-type profile
        for robot_id, limit in (("jackal9", 10), ("husky9", 50)):
            response = await client.post("/robots", json={"robot_id": robot_id})
            assert response.status_code == 201
            assert response.json()["specs"]["max_payload_kg"] == limit
        configured = {"max_payload_kg": 25, "supported_shapes": ["tube"], "arm": "gripper"}
        response = await client.post("/robots", json={"robot_id": "lifter", "specs": configured})
        assert response.status_code == 201
        assert response.json()["specs"] == configured
        fleet = {robot["id"]: robot for robot in (await client.get("/robots")).json()}
        assert fleet["lifter"]["specs"] == configured

    mission_id = (await db.create_mission("Heavy load", status="PLANNED"))["id"]
    task = await db.create_task(
        mission_id,
        1,
        "NAVIGATE_TO",
        "dock",
        step_key="heavy",
        required_capability="NAVIGATE",
        params={"min_payload_kg": 25},
    )
    assert await db.claim_next_task("jackal9") is None
    claimed = await db.claim_next_task("husky9")
    assert claimed and claimed["id"] == task["id"]


@pytest.mark.asyncio
async def test_arm_and_shape_match_in_an_eight_robot_fleet(services):
    db, _ = services
    robot_ids = ["husky1", "husky2", "husky3", "jackal1", "jackal2", "gripper", "cradle", "loader"]
    for robot_id in robot_ids[:5]:
        await db.register_robot(robot_id)
    for robot_id, attachment, shape in (
        ("gripper", "GRIP", "box"),
        ("cradle", "CARRY", "tube"),
        ("loader", "GRIP", "tube"),
    ):
        await db.register_robot(
            robot_id,
            capabilities=["NAVIGATE", attachment],
            specs={"max_payload_kg": 20, "arm": attachment.lower(), "supported_shapes": [shape]},
        )
    mission_id = (await db.create_mission("Move a tube", status="PLANNED"))["id"]
    task = await db.create_task(
        mission_id,
        1,
        "NAVIGATE_TO",
        "dock",
        step_key="tube",
        required_capability="NAVIGATE",
        params={"min_payload_kg": 15, "required_capabilities": ["GRIP"], "required_shape": "tube"},
    )
    for robot_id in robot_ids[:-1]:
        assert await db.claim_next_task(robot_id) is None
    claimed = await db.claim_next_task("loader")
    assert claimed and claimed["id"] == task["id"]
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    plan = PlannedMissionDAG.model_validate(
        {
            "mission_summary": "Move a tube",
            "steps": [
                {
                    "step_key": "tube",
                    "primitive_type": "NAVIGATE_TO",
                    "target_node": "dock",
                    "required_capability": "GRIP",
                    "params": {"required_shape": "tube", "min_payload_kg": 15},
                },
            ],
        }
    )
    grounded, errors = validate_dag(plan, topo, await db.list_all_robots(), [])
    assert grounded and not errors


@pytest.mark.parametrize("constraints", [{"min_payload_kg": 51}, {"required_shape": "tube"}])
def test_validator_rejects_infeasible_payload_or_shape(constraints):
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    fleet = [
        {
            "id": "husky1",
            "status": "IDLE",
            "capabilities": ["NAVIGATE"],
            "specs": {"max_payload_kg": 50, "supported_shapes": ["box"]},
        },
        {
            "id": "loader",
            "status": "MAINTENANCE",
            "capabilities": ["NAVIGATE"],
            "specs": {"max_payload_kg": 80, "supported_shapes": ["tube"]},
        },
    ]
    plan = PlannedMissionDAG.model_validate(
        {
            "mission_summary": "Cargo",
            "steps": [
                {
                    "step_key": "go",
                    "primitive_type": "NAVIGATE_TO",
                    "target_node": "dock",
                    "required_capability": "NAVIGATE",
                    "params": constraints,
                },
            ],
        }
    )
    grounded, errors = validate_dag(plan, topo, fleet, [])
    assert grounded is None
    assert len(errors) == 1 and "No IDLE or BUSY robot satisfies step 'go'" in errors[0]
