"""Phase 2 coverage for grounded planning, validation, and worker recovery."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_stress_failures import BACKEND
from test_stress_failures import services as postgres_redis_services

from stores.agents.graph import build_graph
from stores.agents.interpretation import PlannedMissionDAG
from stores.agents.prompts import build_interpretation_messages
from stores.agents.validator import validate_dag
from stores.agents.worker import MissionWorker
from stores.redis.RedisStore import CHANNEL_MISSION_NEW
from stores.topo.TopoGraphStore import TopoGraphStore, extract_relevant_location_summary

services = postgres_redis_services

FLEET = [
    {
        "id": "husky1",
        "robot_type": "husky",
        "status": "BUSY",
        "current_node": "home",
        "capabilities": ["NAVIGATE", "TRANSPORT_HEAVY"],
        "specs": {"max_payload_kg": 50, "arm": "none", "supported_shapes": ["box"]},
    },
    {
        "id": "jackal1",
        "robot_type": "jackal",
        "status": "IDLE",
        "current_node": "truck",
        "capabilities": ["NAVIGATE", "INSPECT", "SCOUT"],
        "specs": {"max_payload_kg": 10, "arm": "none", "supported_shapes": ["small_box"]},
    },
]


class MockLLM:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.messages = []

    async def ainvoke(self, messages):
        self.messages.append(messages)
        return SimpleNamespace(content=next(self.responses))


class FleetDB:
    def __init__(self, fleet):
        self.fleet = fleet

    async def list_all_robots(self):
        return self.fleet


@pytest.fixture
def topo():
    return TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()


def step(key, primitive, node, capability, group=None, parents=()):
    return {
        "step_key": key,
        "primitive_type": primitive,
        "target_node": node,
        "required_capability": capability,
        "affinity_group": group,
        "depends_on": list(parents),
    }


def delivery_plan():
    return {
        "mission_summary": "Inspect and deliver",
        "steps": [
            step(
                "inspect", "INSPECT_ZONE", "shipping dock conveyor", "INSPECT", "scout", ["scout"]
            ),
            step("scout", "NAVIGATE_TO", "dock", "INSPECT", "scout"),
            step("pickup", "NAVIGATE_TO", "box A-037", "TRANSPORT_HEAVY", "cargo"),
            {
                **step(
                    "load", "WAIT_FOR_LOAD", "box_a_037", "TRANSPORT_HEAVY", "cargo", ["pickup"]
                ),
                "params": {"item": "box_a_037"},
            },
            step("deliver", "NAVIGATE_TO", "dock", "TRANSPORT_HEAVY", "cargo", ["inspect", "load"]),
            {
                **step(
                    "unload", "WAIT_FOR_UNLOAD", "dock", "TRANSPORT_HEAVY", "cargo", ["deliver"]
                ),
                "params": {"item": "box_a_037"},
            },
        ],
    }


def navigate_plan(target="dock"):
    return {
        "mission_summary": "Navigate",
        "steps": [step("go", "NAVIGATE_TO", target, "NAVIGATE")],
    }


def test_targeted_summary_includes_all_requested_box_variants_and_preserves_landmarks(topo):
    text = "Pick up box_a_037, BOX B-42 and slot c031, then visit d 18. Skip slot A-999."
    summary = extract_relevant_location_summary(topo, text)
    full = topo.location_summary()
    assert set(summary) == set(full)
    for zone, data in summary.items():
        assert data["landmarks"] == full[zone]["landmarks"]
        assert data["junctions"] == full[zone]["junctions"]
        assert data["boxes"][:6] == full[zone]["boxes"][:6]

    boxes = {box["id"] for data in summary.values() for box in data["boxes"]}
    requested = {"box_a_037", "box_b_042", "box_c_031", "box_d_018"}
    assert requested <= boxes
    assert len(boxes) == 28
    assert sum(len(data["boxes"]) for data in full.values()) == 575
    assert "box_a_999" not in boxes

    messages = build_interpretation_messages(text, summary, FLEET, [])
    assert all(box_id in messages[0][1] for box_id in requested)
    assert "box_a_100" not in messages[0][1]

    only_requested = extract_relevant_location_summary(topo, text, max_boxes_per_zone=0)
    assert {box["id"] for data in only_requested.values() for box in data["boxes"]} == requested


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("invalid_case", "feedback"),
    [
        (
            "cycle",
            "Dependency cycle prevents ordering these steps: inspect, scout, deliver, unload.",
        ),
        (
            "unknown-node",
            "Step 'inspect' target location 'dock 99' is not a known node ID or exact label.",
        ),
        ("primitive-capability", "Step 'inspect' (INSPECT_ZONE) must require INSPECT."),
        ("fleet-capability", "No IDLE or BUSY robot has required capability 'INSPECT'."),
        (
            "parallel-affinity",
            (
                "Affinity group 'scout' must be strictly ordered: 'inspect' and "
                "'scout' can run concurrently."
            ),
        ),
        ("malformed", "steps.0.target_node: Field required"),
    ],
)
async def test_corrects_dag_using_exact_validator_feedback(topo, invalid_case, feedback):
    corrected = delivery_plan()
    bad = deepcopy(corrected)
    fleet = deepcopy(FLEET)
    if invalid_case == "cycle":
        bad["steps"][1]["depends_on"] = ["inspect"]
    elif invalid_case == "unknown-node":
        bad["steps"][0]["target_node"] = "dock 99"
    elif invalid_case == "primitive-capability":
        bad["steps"][0]["required_capability"] = "TRANSPORT_HEAVY"
    elif invalid_case == "fleet-capability":
        fleet[1]["status"] = "MAINTENANCE"
        corrected = navigate_plan("centre of zone A")
    elif invalid_case == "parallel-affinity":
        bad["steps"][0]["depends_on"] = []
    else:
        del bad["steps"][0]["target_node"]

    llm = MockLLM(json.dumps(bad), json.dumps(corrected))
    graph = build_graph(db=FleetDB(fleet), topo=topo, llm=llm)
    result = await graph.ainvoke({"text": "Plan the warehouse operation."})

    assert result["status"] == "PLANNED"
    assert result["validation_attempts"] == 2
    assert result["validation_errors"] == []
    assert result["retry_validation"] is False
    assert result["dag_plan"]["validation_stats"] == {"attempts": 2, "retries": 1}
    assert len(llm.messages) == 2
    assert f"- {feedback}" in llm.messages[1][-1][1].splitlines()
    steps = result["dag_plan"]["steps"]
    assert [task["sequence_order"] for task in steps] == list(range(1, len(steps) + 1))
    if invalid_case == "fleet-capability":
        assert steps[0]["target_node"] == "zone_a"
    else:
        assert {task["step_key"] for task in steps if not task["depends_on"]} == {"scout", "pickup"}
        assert [task["target_node"] for task in steps] == [
            "dock",
            "box_a_037",
            "dock",
            "box_a_037",
            "dock",
            "dock",
        ]


@pytest.mark.parametrize(
    "plan",
    [
        {"mission_summary": "No steps"},
        {**navigate_plan("dock 99"), "infeasible_reason": "The destination is unavailable."},
    ],
)
@pytest.mark.asyncio
async def test_infeasible_or_empty_plan_rejects_without_correction(topo, plan):
    llm = MockLLM(plan)
    graph = build_graph(topo=topo, llm=llm)
    result = await graph.ainvoke({"text": "Go to the dock."})

    assert result["status"] == "REJECTED"
    assert result["tasks"] == []
    assert result["validation_attempts"] == 1
    assert result["validation_errors"] == [
        plan.get("infeasible_reason") or "The planner returned an empty DAG."
    ]
    assert len(llm.messages) == 1


@pytest.mark.parametrize(
    "text", ["Go to an available shipping dock.", "Go to the dock or the truck."]
)
def test_quarantine_feedback_lists_available_same_type_nodes_and_honors_fixed_request(topo, text):
    plan = PlannedMissionDAG.model_validate(navigate_plan("shipping dock conveyor"))
    grounded, errors = validate_dag(plan, topo, FLEET, ["dock"], text=text)
    assert grounded is None
    assert errors == [
        "Step 'go' targets quarantined or blocked node 'dock'. Available dock nodes: truck."
    ]
    grounded, errors = validate_dag(
        plan, topo, FLEET, ["dock"], text="Go to the shipping dock conveyor."
    )
    assert grounded and grounded["steps"][0]["target_node"] == "dock"
    assert errors == []


def test_affinity_group_accounts_for_robots_that_can_return_to_service(topo):
    fleet = deepcopy(FLEET)
    fleet[0]["status"] = "MAINTENANCE"
    plan = PlannedMissionDAG.model_validate(
        {
            "mission_summary": "Inspect and report",
            "steps": [
                step("go", "NAVIGATE_TO", "zone_a", "NAVIGATE", "scout"),
                step("report", "REPORT_STATUS", "zone_a", "INSPECT", "scout", ["go"]),
            ],
        }
    )
    grounded, errors = validate_dag(plan, topo, fleet, [])
    assert grounded is None
    assert errors == [
        (
            "Robot 'husky1' can start affinity group 'scout' but lacks INSPECT or specs for step "
            "'report'. Apply the group's capability and spec constraints to its first step."
        )
    ]


@pytest.mark.parametrize(
    "mistake", ["duplicate-key", "unknown-dep", "inspect-indirect", "wrong-load-node", "no-load"]
)
def test_validator_rejects_broken_dependencies_and_domain_semantics(topo, mistake):
    plan = delivery_plan()
    tasks = plan["steps"]
    if mistake == "duplicate-key":
        tasks[1]["step_key"] = "inspect"
        expected = "Duplicate step_key 'inspect'."
    elif mistake == "unknown-dep":
        tasks[0]["depends_on"] = ["missing"]
        expected = "Step 'inspect' depends on unknown step_key 'missing'."
    elif mistake == "inspect-indirect":
        tasks.append(step("report", "REPORT_STATUS", "dock", "INSPECT", "scout", ["scout"]))
        tasks[0]["depends_on"] = ["report"]
        expected = "Step 'inspect' (INSPECT_ZONE) must directly depend on 'scout'."
    elif mistake == "wrong-load-node":
        tasks[3]["target_node"] = "box_a_001"
        expected = (
            "Step 'load' (WAIT_FOR_LOAD) must follow NAVIGATE_TO 'box_a_001' with "
            "TRANSPORT_HEAVY in the same affinity_group."
        )
    else:
        tasks.pop(3)
        tasks[3]["depends_on"] = ["inspect", "pickup"]
        expected = (
            "Step 'unload' (WAIT_FOR_UNLOAD) must transitively depend on WAIT_FOR_LOAD "
            "in the same affinity_group before the destination navigation."
        )

    grounded, errors = validate_dag(PlannedMissionDAG.model_validate(plan), topo, FLEET, [])
    assert grounded is None
    assert expected in errors


def test_contingency_labels_are_grounded_and_fallback_is_checked(topo):
    plan = navigate_plan("truck")
    rule = {
        "trigger_node": "shipping dock conveyor",
        "condition": "BLOCKED",
        "fallback_node": "delivery truck",
        "requires_inspection": True,
    }
    plan["contingency_rules"] = [rule]
    grounded, errors = validate_dag(PlannedMissionDAG.model_validate(plan), topo, FLEET, ["dock"])
    assert errors == []
    assert grounded and grounded["contingency_rules"] == [
        {**rule, "trigger_node": "dock", "fallback_node": "truck"}
    ]

    rule["fallback_node"] = "truck 99"
    grounded, errors = validate_dag(PlannedMissionDAG.model_validate(plan), topo, FLEET, ["dock"])
    assert grounded is None
    assert errors == [
        "Contingency 1 fallback location 'truck 99' is not a known node ID or exact label."
    ]


@pytest.mark.asyncio
async def test_worker_persists_fresh_and_resumes_interrupted_parsed_dag(
    services, topo, monkeypatch
):
    db, redis = services
    assert redis.redis is not None
    assert db.pool is not None
    for robot in FLEET:
        await db.register_robot(robot["id"], robot["current_node"])
        await db.set_robot_status(robot["id"], robot["status"])

    llm = MockLLM(delivery_plan(), delivery_plan())
    worker = MissionWorker(db=db, topo=topo, redis_client=redis, llm=llm)
    text = "Inspect the shipping dock conveyor while picking up box_a_037, then deliver."
    try:
        await redis.set_quarantine("truck", [])
        await redis.redis.set("sim:zone_blocked:zone_b", "1")
        fresh = await worker.handle_message(
            {"channel": CHANNEL_MISSION_NEW, "data": {"text": text}}
        )
    finally:
        await redis.clear_quarantine("truck", [])
        await redis.redis.delete("sim:zone_blocked:zone_b")

    assert fresh and fresh["status"] == "PLANNED"
    system_prompt = llm.messages[0][0][1]
    assert json.dumps(FLEET, sort_keys=True) in system_prompt
    assert '["truck", "zone_b"]' in system_prompt
    assert "box_a_037" in system_prompt

    mission_id = fresh["mission_id"]
    saved = await db.get_mission(mission_id)
    assert saved and saved["status"] == "PLANNED" and saved["plan"] == fresh["dag_plan"]
    persisted = await db.list_mission_tasks(mission_id)
    assert len(persisted) == 6
    for row, planned_step in zip(persisted, saved["plan"]["steps"], strict=True):
        assert {field: row[field] for field in planned_step} == planned_step

    interrupted_id = (await db.create_mission(text))["id"]
    insert_batch = db.create_tasks_batch

    async def failed_insert(*args, **kwargs):
        assert kwargs["from_parsed"] is True
        raise RuntimeError("interrupted before the task batch")

    with monkeypatch.context() as patch:
        patch.setattr(db, "create_tasks_batch", failed_insert)
        with pytest.raises(RuntimeError, match="interrupted before the task batch"):
            await worker.handle_message(
                {"channel": CHANNEL_MISSION_NEW, "data": {"mission_id": interrupted_id}}
            )

    parsed = await db.get_mission(interrupted_id)
    assert parsed and parsed["status"] == "PARSED" and parsed["plan"] == saved["plan"]
    assert await db.list_mission_tasks(interrupted_id) == []
    await db.pool.execute(
        "UPDATE missions SET updated_at = NOW() - INTERVAL '1 minute' WHERE id = $1",
        interrupted_id,
    )

    recovery_worker = MissionWorker(db=db, topo=topo, redis_client=redis, llm=None)

    async def resumed_insert(mission_id, steps, *, from_parsed):
        assert steps == parsed["plan"]["steps"]
        assert from_parsed
        return await insert_batch(mission_id, steps, from_parsed=from_parsed)

    monkeypatch.setattr(db, "create_tasks_batch", resumed_insert)
    results = await recovery_worker.sweep_submitted_missions()
    assert len(results) == 1 and results[0]["status"] == "PLANNED"
    resumed = await db.get_mission(interrupted_id)
    assert resumed and resumed["status"] == "PLANNED" and resumed["plan"] == parsed["plan"]
    assert [row["step_key"] for row in await db.list_mission_tasks(interrupted_id)] == [
        row["step_key"] for row in persisted
    ]
    assert await recovery_worker.sweep_submitted_missions() == []
    assert len(llm.messages) == 2


@pytest.mark.asyncio
async def test_worker_rejects_after_two_retries_and_persists_validation_errors(services, topo):
    db, redis = services
    await db.register_robot("husky1", "home")
    llm = MockLLM(
        "unstructured response", navigate_plan("dock 99"), navigate_plan("loading bay 99")
    )
    worker = MissionWorker(db=db, topo=topo, redis_client=redis, llm=llm)
    result = await worker.handle_message(
        {"channel": CHANNEL_MISSION_NEW, "data": {"text": "Go to loading bay 99."}}
    )

    assert result and result["status"] == "REJECTED"
    assert result["validation_attempts"] == len(llm.messages) == 3
    assert "Could not read DAG JSON: no JSON object found" in llm.messages[1][-1][1]
    assert "Step 'go' target location 'dock 99'" in llm.messages[2][-1][1]
    mission_id = result["mission_id"]
    assert await db.list_mission_tasks(mission_id) == []
    saved = await db.get_mission(mission_id)
    assert saved and saved["status"] == "REJECTED"
    assert saved["plan"] == {
        "validation_errors": result["validation_errors"],
        "validation_stats": {"attempts": 3, "retries": 2},
    }
