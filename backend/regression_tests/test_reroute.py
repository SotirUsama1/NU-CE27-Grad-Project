"""Part C steps 3 and 4: values.detours with a failed drive, the supervisor's REROUTE, and the detour's drive."""

import json
from types import SimpleNamespace

import pytest
from test_stress_failures import BACKEND
from test_stress_failures import services as postgres_redis_services

from stores.agents import triage_dag
from stores.agents.reroute import reroute_outcome
from stores.redis.blocked_spots import blocked_spots, clear_spot
from stores.ros.RosBridgeStore import NavigationResult
from stores.topo import TopoGraphStore
from tasks import detour_registry
from tasks.detour_offer import add_detours

services = postgres_redis_services
TASK = {"primitive_type": "NAVIGATE_TO", "target_node": "staging"}
POSE = (7.4, 14.8, 0.0)
TOPO = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()


async def _value(value):
    return value


def fleet(redis, calls=None, crossing=(7.4, 13.8)):
    detour_registry._paths.pop("husky1", None)  # a sim test's last path would aim the spot

    calls = [] if calls is None else calls

    def path_action(robot, name, kind, args, timeout, cancel):
        calls.append((robot, name, args))
        poses = [{"pose": {"position": {"x": x, "y": y}}} for x, y in (POSE[:2], crossing)]
        return _value(NavigationResult("g", name, 4, True, {"path": {"poses": poses}}))

    bridge = SimpleNamespace(
        poses={"husky1": POSE},
        node_xy=lambda target: (0.16, 26.4),
        _travel_heading=lambda robot, xy: 0.0,
        path_action=path_action,
    )
    return SimpleNamespace(
        topo_graph=TOPO, redis=redis, rosbridge_client=bridge, excluded_edges=set()
    )


@pytest.mark.asyncio
async def test_a_wrong_detour_goes_back_and_the_right_one_is_a_retry_along_it(
    services, monkeypatch
):
    _, redis = services
    failure = {"task_id": "t1", "values": {"no_progress": {"left_m": 9}}}
    await add_detours(fleet(redis), "husky1", TASK, failure)
    offered = failure["values"]["detours"]
    assert [w["label"] for w in offered["ways"]] == ["A", "B", "C"]
    replies = iter([{"decision": "REROUTE", "detour": "Z"}, {"decision": "REROUTE", "detour": "B"}])
    prompts = []

    def ask(messages):
        prompts.append(messages)
        reply = json.dumps({**next(replies), "reason": "pallet", "patch": None})
        return _value(SimpleNamespace(content=reply))

    monkeypatch.setattr(triage_dag, "get_planning_world_state", lambda db, redis: _value(([], [])))
    db = SimpleNamespace(list_mission_tasks=lambda _: _value([]))
    mission = {"id": "m1", "text": "t", "plan": {"steps": []}}
    llm = SimpleNamespace(ainvoke=ask)
    try:
        result = await triage_dag.triage_dag(db, llm, None, redis, mission, failure, 0, 2)
        assert result["decision"] == "RETRY" and "is not one of" in str(prompts[1])
        detour = result["retry_params"]["detour"]
        assert detour["label"] == "B" and detour["robot"] == "husky1" and detour["via"]
        saved = {s["name"] for s in await blocked_spots(redis)}
        assert detour["spot"] in saved  # for every robot now
    finally:
        await clear_spot(redis, offered["spot"]["near"])


@pytest.mark.asyncio
async def test_no_detours_for_a_closed_goal_or_a_timeout(services):
    _, redis = services
    for failure in ({"values": {"closed": True}}, {"timed_out": True, "values": {}}):
        await add_detours(fleet(redis), "husky1", TASK, failure)
        assert "detours" not in failure["values"]


@pytest.mark.asyncio
async def test_a_reroute_without_a_label_is_asked_again(services):
    _, redis = services
    failure = {"task_id": "t1", "values": {"no_progress": {"left_m": 9}}}
    await add_detours(fleet(redis), "husky1", TASK, failure)
    try:
        choice = SimpleNamespace(detour=None, reason="a box")
        result, errors = await reroute_outcome(choice, failure, [], redis)
        assert result is None and errors == ["REROUTE needs \"detour\": one of ['A', 'B', 'C']."]
    finally:
        await clear_spot(redis, failure["values"]["detours"]["spot"]["near"])
