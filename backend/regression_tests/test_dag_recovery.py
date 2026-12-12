"""Exercise closed-loop repairs through real PostgreSQL, Redis, and worker events."""

import json
from types import SimpleNamespace

import pytest
from test_stress_failures import BACKEND
from test_stress_failures import services as postgres_redis_services

from helpers.config import get_settings
from stores.agents.worker import MissionWorker
from stores.redis.RedisStore import CHANNEL_MISSION_NEW, CHANNEL_NAV2_FAILURE
from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from stores.topo import TopoGraphStore
from tasks.dispatcher import Dispatcher

services = postgres_redis_services


def step(key, primitive, node, previous=(), *, group="cargo", capability="CARRY", item=None):
    params = {"min_payload_kg": 18, "required_shape": "box"} if group.startswith("cargo") else {}
    if item:
        params["item"] = item
    return {
        "step_key": key,
        "primitive_type": primitive,
        "target_node": node,
        "required_capability": capability,
        "affinity_group": group,
        "depends_on": list(previous),
        "params": params,
    }


def transport(item, destination, *, initial=(), checks=(), group="cargo", prefix=""):
    return [
        step(prefix + "pick", "NAVIGATE_TO", item, initial, group=group),
        step(prefix + "load", "WAIT_FOR_LOAD", item, [prefix + "pick"], group=group, item=item),
        step(prefix + "drive", "NAVIGATE_TO", destination, [prefix + "load", *checks], group=group),
        step(
            prefix + "unload",
            "WAIT_FOR_UNLOAD",
            destination,
            [prefix + "drive"],
            group=group,
            item=item,
        ),
    ]


def inspect(node, previous=()):
    return [
        step("go_" + node, "NAVIGATE_TO", node, previous, group="scout", capability="INSPECT"),
        step(
            "check_" + node,
            "INSPECT_ZONE",
            node,
            ["go_" + node],
            group="scout",
            capability="INSPECT",
        ),
    ]


def divert(item, dependencies):
    return [
        step("divert", "NAVIGATE_TO", "staging", dependencies),
        step("deliver", "WAIT_FOR_UNLOAD", "staging", ["divert"], item=item),
        step("report", "REPORT_STATUS", "staging", ["deliver"]),
    ]


def patch(canceled, steps, *, retire=False):
    return {
        "decision": "PATCH_DAG",
        "reason": "Recover the authorized delivery",
        "patch": {
            "cancel_step_keys": canceled,
            "add_steps": steps,
            "retire_robot_to_maintenance": retire,
        },
    }


class FixtureLLM:
    def __init__(self, *replies):
        self.replies = iter(replies)
        self.messages = []

    async def ainvoke(self, messages):
        self.messages.append(messages)
        return SimpleNamespace(content=next(self.replies))


class Navigation:
    def __init__(self, abort):
        self.abort = abort

    async def dispatch_navigate_to_node(self, namespace, node_id, **kwargs):
        reason = self.abort.get((namespace, node_id))
        return NavigationResult(
            goal_id=f"nav:{namespace}:{node_id}",
            status=GoalStatus.STATUS_ABORTED if reason else GoalStatus.STATUS_SUCCEEDED,
            success=not reason,
            action="navigate_to_pose",
            values={"reason": reason} if reason else {},
        )


async def setup(services, monkeypatch, steps, decisions, *, rules=(), abort=None):
    db, redis = services
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    for robot in ("husky1", "husky2", "jackal1"):
        await db.register_robot(robot, "home")
    monkeypatch.setattr(get_settings(), "LOAD_UNLOAD_DELAY_S", 0)
    planner = {"mission_summary": "Recoverable mission", "steps": steps, "contingency_rules": rules}
    # Round-trip through JSON to reproduce chat output arrays.
    llm = FixtureLLM(json.dumps(planner), *decisions)
    worker = MissionWorker(db=db, topo=topo, redis_client=redis, llm=llm)
    planned = await worker.handle_message(
        {"channel": CHANNEL_MISSION_NEW, "data": {"text": "Execute this mission and contingency."}}
    )
    assert planned and planned["status"] == "PLANNED"
    dispatcher = Dispatcher(db, redis, topo, rosbridge_client=Navigation(abort or {}))
    return db, redis, planned["mission_id"], llm, worker, dispatcher


async def run_step(db, dispatcher, key, robot):
    task = await db.claim_next_task(robot)
    assert task and task["step_key"] == key
    await db.set_robot_status(robot, "BUSY")
    current = (await db.get_robot(robot))["current_node"]
    await dispatcher._execute_claimed_task(robot, task, [], None, current)


async def handle_failure(db, worker):
    [event] = await db.list_pending_failures()
    message = {"channel": CHANNEL_NAV2_FAILURE, "data": event}
    result = await worker.handle_message(message)
    assert await worker.handle_message(message) is None
    return result, event


def dock_rule(condition, inspection=False):
    return {
        "trigger_node": "dock",
        "condition": condition,
        "fallback_node": "staging",
        "requires_inspection": inspection,
    }


@pytest.mark.asyncio
async def test_t3_01_blocked_inspection_diverts_to_verified_fallback(services, monkeypatch):
    item = "box_a_037"
    steps = (
        inspect("dock")
        + inspect("staging", ["check_dock"])
        + transport(item, "dock", checks=["check_dock", "check_staging"])
    )
    decision = patch(
        ["go_staging", "check_staging", "drive", "unload"],
        [
            step(
                "fallback_go",
                "NAVIGATE_TO",
                "staging",
                ["go_dock"],
                group="scout",
                capability="INSPECT",
            ),
            step(
                "fallback_check",
                "INSPECT_ZONE",
                "staging",
                ["fallback_go"],
                group="scout",
                capability="INSPECT",
            ),
            *divert(item, ["load", "fallback_check"]),
        ],
    )
    db, redis, mission_id, llm, worker, dispatcher = await setup(
        services, monkeypatch, steps, [decision], rules=[dock_rule("BLOCKED", True)]
    )
    assert redis.redis is not None
    await run_step(db, dispatcher, "pick", "husky1")
    await run_step(db, dispatcher, "load", "husky1")
    await run_step(db, dispatcher, "go_dock", "jackal1")
    try:
        await redis.redis.set("sim:zone_blocked:dock", "1")
        await run_step(db, dispatcher, "check_dock", "jackal1")
        result, event = await handle_failure(db, worker)
    finally:
        await redis.redis.delete("sim:zone_blocked:dock")
    assert result and result["decision"] == "PATCH_DAG"
    assert event["values"]["inspection_result"] == "BLOCKED"
    context = json.loads(llm.messages[1][-1][1])
    assert context["failure_context"]["step_key"] == "check_dock"
    assert "dock" in context["quarantined_nodes"]
    assert context["fleet_state"][0]["specs"]["max_payload_kg"] == 50

    for key, robot in (
        ("fallback_go", "jackal1"),
        ("fallback_check", "jackal1"),
        ("divert", "husky1"),
        ("deliver", "husky1"),
        ("report", "husky1"),
    ):
        await run_step(db, dispatcher, key, robot)
    mission = await db.get_mission(mission_id)
    assert mission["status"] == "COMPLETED"
    [record] = mission["plan"]["supervisory_history"]
    assert record["event_id"] == event["event_id"]
    tasks = {row["step_key"]: row for row in await db.list_mission_tasks(mission_id)}
    assert tasks["check_dock"]["status"] == "FAILED"
    assert tasks["fallback_go"]["params"]["attempts"] == 1
    assert tasks["fallback_check"]["params"]["inspection_result"] == "CLEAR"
    assert tasks["deliver"]["params"]["cargo_verified"] is True


@pytest.mark.asyncio
async def test_t3_02_nav2_abort_diverts_loaded_husky(services, monkeypatch):
    item = "box_c_012"
    db, _, mission_id, _, worker, dispatcher = await setup(
        services,
        monkeypatch,
        transport(item, "dock"),
        [patch(["unload"], divert(item, ["load"]))],
        rules=[dock_rule("UNREACHABLE")],
        abort={("husky1", "dock"): "Goal at dock unreachable: blocked corridor"},
    )
    for key in ("pick", "load", "drive"):
        await run_step(db, dispatcher, key, "husky1")
    result, event = await handle_failure(db, worker)
    assert result and result["decision"] == "PATCH_DAG"
    assert event["status"] == GoalStatus.STATUS_ABORTED
    assert await db.claim_next_task("husky2") is None
    for key in ("divert", "deliver", "report"):
        await run_step(db, dispatcher, key, "husky1")
    assert (await db.get_mission(mission_id))["status"] == "COMPLETED"


@pytest.mark.asyncio
async def test_t3_03_pinned_husky_before_loading_replaced_by_second_husky(services, monkeypatch):
    item = "box_d_018"
    steps = inspect("zone_d") + transport(item, "zone_a", initial=["check_zone_d"])
    replacement = transport(
        item, "zone_a", initial=["check_zone_d"], group="cargo_alt", prefix="alt_"
    )
    db, _, mission_id, _, worker, dispatcher = await setup(
        services,
        monkeypatch,
        steps,
        [patch(["load", "drive", "unload"], replacement, retire=True)],
        abort={("husky1", item): "Robot motor fault / pinned"},
    )
    for key in ("go_zone_d", "check_zone_d"):
        await run_step(db, dispatcher, key, "jackal1")
    await run_step(db, dispatcher, "pick", "husky1")
    result, _ = await handle_failure(db, worker)
    assert result and result["decision"] == "PATCH_DAG"
    assert (await db.get_robot("husky1"))["status"] == "MAINTENANCE"
    for key in ("alt_pick", "alt_load", "alt_drive", "alt_unload"):
        await run_step(db, dispatcher, key, "husky2")
    assert (await db.get_mission(mission_id))["status"] == "COMPLETED"


@pytest.mark.asyncio
async def test_ungrounded_patch_retries_then_escalates_without_inserts(services, monkeypatch):
    item = "box_c_012"
    bad_steps = divert(item, ["load"])
    bad_steps[0]["target_node"] = "loading bay 99"
    decision = patch(["unload"], bad_steps)
    db, _, mission_id, llm, worker, dispatcher = await setup(
        services,
        monkeypatch,
        transport(item, "dock"),
        [decision, decision],
        rules=[dock_rule("UNREACHABLE")],
        abort={("husky1", "dock"): "Goal at dock unreachable"},
    )
    for key in ("pick", "load", "drive"):
        await run_step(db, dispatcher, key, "husky1")
    result, _ = await handle_failure(db, worker)
    assert result and result["decision"] == "ESCALATE"
    assert result["validation_attempts"] == 2
    assert result["validation_errors"][0] in llm.messages[2][-1][1]
    assert "loading bay 99" in result["validation_errors"][0]
    mission = await db.get_mission(mission_id)
    assert mission["status"] == "ESCALATED"
    assert "supervisory_history" not in mission["plan"]
    assert len(await db.list_mission_tasks(mission_id)) == 4
