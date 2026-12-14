"""Group 1 backend guards (docs/plans/PLAN.md): a plan names only boxes its prompt showed (#12), and a failure
that can never pass is not retried (#11). S9 / S9b of 2026-12-14."""

import json
from types import SimpleNamespace

import pytest
from compact_plans import pick, place, plan
from test_drive_recovery import NAV, aborted

from stores.agents import triage_dag
from stores.agents.compact.read import read_compact
from stores.agents.compact.shown import shown_boxes, unshown_errors
from stores.agents.replanning import outcome
from stores.ros.RosBridgeStore import NavigationResult
from stores.topo.path_reservations import reaching
from tasks.drive_failure import failure_from_result

A, A7, D = "box_a_037", "box_a_007", "box_d_006"
SUMMARY = {"A": {"boxes": [{"id": f"box_a_00{n}", "label": f"A-00{n}"} for n in range(1, 7)]}}
FACTS = [{"id": A}, {"id": D}]


def test_a_box_the_prompt_never_showed_goes_back_with_the_nearest_shown_id():
    shown = shown_boxes(SUMMARY, FACTS, None)
    [error] = unshown_errors(plan(pick("a037", A7), place("put", A7, "dock")), shown)
    assert error.startswith(f"{A7} is not a box shown above") and "Did you mean" in error
    assert unshown_errors(plan(pick("a037", A), place("put", A, "dock")), shown) == []


def test_the_planner_path_rejects_it_and_without_a_prompt_nothing_is_checked():
    data = {"summary": "s", "steps": [pick("a037", A7), place("put", A7, "dock")]}
    shown = shown_boxes(SUMMARY, FACTS, None)
    assert read_compact(data, shown=shown)["planning_failure"] == {"stage": "validator"}
    assert read_compact(data)["planning_failure"] is None


def test_a_place_that_does_not_exist_is_a_permanent_failure():
    reason = "NOT_REACHABLE: could not drive to shelf_box_a_007: no place called 'shelf_box_a_007'"
    load = {**NAV, "primitive_type": "WAIT_FOR_LOAD"}
    failure = failure_from_result(aborted("pick", reason=reason), load)
    assert failure is not None and failure["values"]["permanent"] is True
    other = failure_from_result(aborted("pick", reason="NOT_HELD"), load)
    assert other is not None and "permanent" not in other["values"]


@pytest.mark.asyncio
async def test_the_llm_retrying_a_permanent_failure_gets_a_replan(monkeypatch):
    calls = []

    async def replan(*args):
        calls.append(args)
        return {"decision": "PATCH_DAG"}

    async def world(db, redis):
        return [], []

    tasks = [{"step_key": "a037_load", "id": "t1"}]
    db = SimpleNamespace(list_mission_tasks=lambda _: _async(tasks))
    reply = json.dumps({"decision": "RETRY", "reason": "transient", "patch": None})
    llm = SimpleNamespace(ainvoke=lambda _: _async(SimpleNamespace(content=reply)))
    monkeypatch.setattr(triage_dag, "replan_outcome", replan)
    monkeypatch.setattr(triage_dag, "get_planning_world_state", world)
    mission = {"id": "m1", "text": "t", "plan": {"steps": []}}
    failure = {"task_id": "t1", "values": {"permanent": True}}
    assert (await triage_dag.triage_dag(db, llm, None, None, mission, failure, 0, 2)) == {
        "decision": "PATCH_DAG"
    }
    assert calls and calls[0][-1] is True  # permanent: no RETRY if the replan is not valid


@pytest.mark.asyncio
async def test_a_permanent_failure_with_no_valid_replan_escalates(monkeypatch):
    async def replan(*args):
        return None, ["bad plan"]

    monkeypatch.setattr(outcome, "replan_compact", replan)
    result = await outcome.replan_outcome(None, None, None, {}, [], {}, [], [], "x", [], True)
    assert result["decision"] == "ESCALATE" and "bad plan" in result["decision_reason"]


async def _async(value):
    return value


@pytest.mark.parametrize(("end", "ok"), [((-1.84, 24.0), True), ((1.06, 22.53), False)])
def test_a_path_stopping_short_of_the_goal_counts_as_no_path_yet(end, ok):
    """S9c: mir1's path to the dock stopped 2.9 m short (husky1 next to it); it raised, and escalated at once."""
    path = {"poses": [{"pose": {"position": dict(zip("xy", end, strict=True))}}]}
    plan = reaching(NavigationResult("g", "compute_path", 4, True, {"path": path}), (-1.84, 24.2))
    assert (plan.success, plan.aborted) == (ok, not ok)
