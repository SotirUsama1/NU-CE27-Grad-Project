"""A real REPLAN (docs/plans/PLAN.md): the compact planner plans the work still to do; it becomes a PATCH_DAG."""

import json
from types import SimpleNamespace

import pytest
from compact_plans import EASY, inspect, pick, place
from test_planning_easy import BACKEND, fleet

from stores.agents.compact.expand import expand_plan
from stores.agents.interpretation.schema import PlannedMissionDAG
from stores.agents.replanning import outcome
from stores.agents.replanning.planner import replan_compact
from stores.agents.validator import validate_dag
from stores.topo import TopoGraphStore

A, D = "box_a_037", "box_d_006"
TEXT = "Check the dock first, then bring box D-006 there; also bring box A-037 to the dock."
# truck gate, as in S9: A-037 delivered, mir1 holds D-006, jackal1 failed its drive to the dock
DONE = {"a_go": "husky1", "a_load": "husky1", "ap_go": "husky1", "ap_unload": "husky1"}
DONE |= {"d_go": "mir1", "d_load": "mir1"}


class LLM:
    def __init__(self, *replies):
        self.replies, self.prompts = [json.dumps(r) for r in replies], []

    async def ainvoke(self, messages):
        self.prompts.append(messages[-1][1])
        return SimpleNamespace(content=self.replies.pop(0))


@pytest.fixture(scope="module")
def topo():
    return TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()


@pytest.fixture
def mission(topo):
    dag = PlannedMissionDAG.model_validate(expand_plan(EASY["EASY_PARALLEL_TRUCK_GATE"]))
    grounded, errors = validate_dag(dag, topo, fleet(), [])
    assert not errors
    rows = [
        {**step, "id": step["step_key"], "status": "PENDING", "assigned_robot_id": None}
        for step in grounded["steps"]
    ]
    for row in rows:
        if row["step_key"] in DONE:
            row.update(status="COMPLETED", assigned_robot_id=DONE[row["step_key"]])
        if row["step_key"] == "check_go":
            row.update(status="FAILED", assigned_robot_id="jackal1")
    plan = {"mission_summary": "truck gate", "steps": grounded["steps"]}
    failure = {"task_id": "check_go", "robot_id": "jackal1", "step_key": "check_go"}
    failure |= {"node_id": "dock", "reason": "Failed to make progress"}
    return {"id": "m1", "text": TEXT, "plan": plan}, rows, failure


async def run(topo, mission, *answers):
    llm = LLM(*({"summary": "the rest", "steps": list(steps)} for steps in answers))
    patch, errors = await replan_compact(object(), llm, topo, *mission, fleet(), [])
    return patch, errors, llm


@pytest.mark.asyncio
async def test_a_held_box_is_placed_without_a_pick_after_its_load(topo, mission):
    patch, errors, llm = await run(
        topo, mission, (inspect("c", "dock"), place("p", D, "dock", "c"))
    )
    assert errors == []
    assert set(patch["cancel_step_keys"]) == {"check_check", "dp_go", "dp_unload"}
    steps = {step["step_key"]: step for step in patch["new_steps"]}
    assert set(steps) == {"r1_c_go", "r1_c_check", "r1_p_go", "r1_p_unload"}
    assert set(steps["r1_p_go"]["depends_on"]) == {"d_load", "r1_c_check"}
    note = llm.prompts[0]
    assert f"Held by a robot now, PLACE it with no PICK: {D}" in note and f"{A} at dock" in note
    assert f"Still to do: INSPECT dock, {D} (held by mir1) to dock" in note


@pytest.mark.asyncio
async def test_repicking_a_held_or_delivered_box_goes_back_then_falls_back(topo, mission):
    held_again = (inspect("c", "dock"), pick("d", D), place("p", D, "dock", "c"))
    delivered_again = (pick("a", A), place("ap", A, "dock"))
    patch, errors, llm = await run(topo, mission, held_again, delivered_again)
    assert patch is None and not llm.replies
    assert "again before it is placed" in llm.prompts[1]
    assert f"{A} is already at dock; leave it out." in errors


@pytest.mark.asyncio
async def test_a_replan_becomes_a_patch_or_a_retry(monkeypatch):
    async def replan(*args):
        return answer

    monkeypatch.setattr(outcome, "replan_compact", replan)
    answer = ({"new_steps": []}, [])
    result = await outcome.replan_outcome(None, None, None, {}, [], {}, [], [], "stuck", [])
    assert result["decision"] == "PATCH_DAG" and result["decision_reason"] == "REPLAN: stuck"
    answer = (None, ["bad plan"])
    result = await outcome.replan_outcome(None, None, None, {}, [], {}, [], [], "stuck", [])
    assert result["decision"] == "RETRY" and "bad plan" in result["decision_reason"]
