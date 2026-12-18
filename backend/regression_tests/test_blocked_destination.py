"""A blocked destination with the box on the robot: the other place the mission's text allows, else none (hard-40
H26, H30), through triage_dag."""

import json
from types import SimpleNamespace

import pytest
from compact_plans import pick, place
from test_planning_easy import BACKEND, fleet

from benchmarks.scenarios.hard40_texts import TEXTS
from stores.agents import triage_dag as triage
from stores.agents.compact.expand import expand_plan
from stores.agents.compact.schema import CompactPlan
from stores.agents.interpretation.schema import PlannedMissionDAG
from stores.agents.validator import validate_dag
from stores.topo import TopoGraphStore

A = "box_a_037"


@pytest.fixture(scope="module")
def topo():
    return TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()


def replies(*answers):
    left = [json.dumps(answer) for answer in answers]

    async def ainvoke(_):
        return SimpleNamespace(content=left.pop(0))

    return SimpleNamespace(ainvoke=ainvoke, left=left)


async def recover(topo, text, monkeypatch, *answers):
    """mir1 holds A-037 and its drive to staging failed: the decision of triage_dag on these answers."""
    plan = {"summary": "s", "steps": [pick("a", A), place("p", A, "staging")]}
    dag = PlannedMissionDAG.model_validate(expand_plan(CompactPlan.model_validate(plan)))
    grounded, errors = validate_dag(dag, topo, fleet(), [])
    assert not errors
    done = {"a_go": "COMPLETED", "a_load": "COMPLETED", "p_go": "FAILED"}
    rows = [
        {**step, "id": step["step_key"], "status": done.get(step["step_key"], "PENDING")}
        | {"assigned_robot_id": "mir1" if step["step_key"] in done else None}
        for step in grounded["steps"]
    ]
    failure = {"task_id": "p_go", "robot_id": "mir1", "step_key": "p_go", "values": {}}
    failure |= {"node_id": "staging", "reason": "Goal at staging unreachable: blocked corridor"}

    async def world(*_):
        return fleet(), []

    async def list_mission_tasks(_):
        return rows

    monkeypatch.setattr(triage, "get_planning_world_state", world)
    db = SimpleNamespace(list_mission_tasks=list_mission_tasks)
    mission = {"id": "m", "text": text, "plan": {"mission_summary": "s", "contingency_rules": []}}
    llm = replies(*answers)
    result = await triage.triage_dag(db, llm, topo, None, mission, failure, 0, 2)
    assert not llm.left
    return result


def patch_to(node):
    go = {"step_key": "n_go", "primitive_type": "NAVIGATE_TO", "target_node": node}
    put = {"step_key": "n_put", "primitive_type": "WAIT_FOR_UNLOAD", "target_node": node}
    same = {"required_capability": "CARRY", "affinity_group": f"cargo_{A}"}
    steps = [
        {**go, **same, "depends_on": ["a_load"], "params": {}},
        {**put, **same, "depends_on": ["n_go"], "params": {"item": A}},
    ]
    patch = {"retire_robot_to_maintenance": False, "cancel_step_keys": ["p_unload"]}
    return {"decision": "PATCH_DAG", "reason": "blocked", "patch": {**patch, "add_steps": steps}}


REPLAN = {"decision": "REPLAN", "reason": "blocked", "patch": None}
ZONE_C, DOCK = ({"summary": "s", "steps": [place("q", A, n)]} for n in ("zone_c", "dock"))


@pytest.mark.asyncio
async def test_h26_a_replan_goes_to_the_place_the_text_names(topo, monkeypatch):
    result = await recover(topo, TEXTS["H26"], monkeypatch, REPLAN, ZONE_C)
    assert result["decision"] == "PATCH_DAG"
    assert {s["target_node"] for s in result["dag_patch"]["new_steps"]} == {"zone_c"}


@pytest.mark.asyncio
async def test_h26_two_patches_with_a_guessed_place_are_planned_again(topo, monkeypatch):
    guess = patch_to("zone_c_centre")
    result = await recover(topo, TEXTS["H26"], monkeypatch, guess, guess, ZONE_C)
    assert {s["target_node"] for s in result["dag_patch"]["new_steps"]} == {"zone_c"}


@pytest.mark.asyncio
async def test_h30_a_place_the_text_does_not_allow_is_refused(topo, monkeypatch):
    answers = (REPLAN, ZONE_C, DOCK)
    result = await recover(topo, TEXTS["H30"], monkeypatch, *answers)
    assert result["decision"] == "RETRY" and "authorized target" in result["decision_reason"]
