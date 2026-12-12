"""C6 US2 AC1–AC3: compact plans expand into today's primitives (docs/plans/C6-planning-v2)."""

import pytest
from compact_plans import EASY, inspect, pick, place, plan

from benchmarks.planning import control_dag
from stores.agents.compact import CompactPlan, expand_plan
from stores.agents.interpretation import PlannedMissionDAG


def shape(steps: list[dict]) -> tuple:
    """A DAG with step and group names taken out: what each step does, what it waits for, which run together."""
    label = {
        s["step_key"]: (
            s["primitive_type"],
            s["target_node"],
            s["required_capability"],
            s["params"].get("item"),
        )
        for s in steps
    }
    edges = frozenset((label[s["step_key"]], label[d]) for s in steps for d in s["depends_on"])
    groups: dict[str, set] = {}
    for s in steps:
        groups.setdefault(s["affinity_group"], set()).add(label[s["step_key"]])
    return frozenset(label.values()), edges, frozenset(frozenset(g) for g in groups.values())


@pytest.mark.parametrize("case", sorted(EASY))
def test_easy_cases_expand_to_the_control_dags(case):
    expanded = expand_plan(EASY[case])["steps"]
    assert shape(expanded) == shape(control_dag(case, sequential=False)["steps"])
    PlannedMissionDAG.model_validate(expand_plan(EASY[case]))  # the existing schema accepts it


def test_each_command_expands_to_a_move_and_an_action():
    steps = expand_plan(
        plan(inspect("c", "dock"), pick("p", "box_a_037"), place("q", "box_a_037", "truck"))
    )
    kinds = [(s["step_key"], s["primitive_type"], s["target_node"]) for s in steps["steps"]]
    assert kinds == [
        ("c_go", "NAVIGATE_TO", "dock"),
        ("c_check", "INSPECT_ZONE", "dock"),
        ("p_go", "NAVIGATE_TO", "box_a_037"),
        ("p_load", "WAIT_FOR_LOAD", "box_a_037"),
        ("q_go", "NAVIGATE_TO", "truck"),
        ("q_unload", "WAIT_FOR_UNLOAD", "truck"),
    ]


def test_after_on_a_place_gates_only_the_loaded_trip():
    steps = {s["step_key"]: s for s in expand_plan(EASY["EASY_PARALLEL_TRUCK_GATE"])["steps"]}
    assert steps["d_go"]["depends_on"] == []
    assert steps["dp_go"]["depends_on"] == ["d_load", "check_check"]


def test_slot_place_goes_to_that_box_and_an_infeasible_plan_has_no_steps():
    swap = plan(
        pick("a", "box_a_037"),
        pick("d", "box_d_006"),
        place("ap", "box_a_037", "slot:box_d_006", "d"),
    )
    assert expand_plan(swap)["steps"][-1]["target_node"] == "box_d_006"
    refused = CompactPlan.model_validate(
        {"summary": "no", "infeasible_reason": "too deep", "steps": []}
    )
    assert expand_plan(refused)["steps"] == []
