"""C6 T017: Claude's held-out set is complete, its expectations agree with the carrier check, and a correct
compact plan for it is judged correct."""

from pathlib import Path

import pytest
from compact_plans import inspect, pick, place, plan

from benchmarks.evaluate.plan_checks import plan_verdict
from benchmarks.expectations import EXPECTATIONS, HELDOUT_CLAUDE_KINDS, KINDS
from benchmarks.planning import ground_steps
from benchmarks.scenarios import ALL_SCENARIOS
from helpers.rack_lookup import mission_box_facts
from stores.agents.compact import expand_plan
from stores.agents.compact.carriers import carriers
from stores.topo.TopoGraphStore import TopoGraphStore

TOPO = TopoGraphStore(str(Path(__file__).resolve().parents[1] / "data/topo_graph.json"))
CASES = [case for cases in HELDOUT_CLAUDE_KINDS.values() for case in cases]
BY_ID = {scenario.id: scenario for scenario in ALL_SCENARIOS}


def able(box):
    return tuple(sorted(robot for robot, why in carriers(box).items() if not why))


def verdict(compact, case, rejected=None):
    steps = ground_steps(expand_plan(compact)["steps"], TOPO.ensure_loaded())
    return plan_verdict(steps, EXPECTATIONS[case], rejected)


def test_twenty_cases_over_the_dev_kinds_each_with_a_scenario_and_an_expectation():
    assert len(CASES) == 20 and set(HELDOUT_CLAUDE_KINDS) == set(KINDS)
    assert all(case in BY_ID and case in EXPECTATIONS and BY_ID[case].opt_in for case in CASES)


@pytest.mark.parametrize("case", CASES)
def test_expectations_agree_with_the_carrier_check(case):
    expectation = EXPECTATIONS[case]
    for box, robots in expectation.eligible.items():
        assert able(box) == tuple(sorted(robots)), box
    for box in (*expectation.forbidden, *expectation.rejected):
        if box not in expectation.choice:
            assert able(box) == (), box


@pytest.mark.parametrize("case", CASES)
def test_every_box_the_expectation_names_is_in_the_box_facts(case):
    facts = {fact["id"] for fact in mission_box_facts(BY_ID[case].text)}
    expectation = EXPECTATIONS[case]
    named = (
        {box for box, _ in expectation.deliveries}
        | set(expectation.choice)
        | set(expectation.rejected)
    )
    assert named <= facts, sorted(named - facts)


@pytest.mark.parametrize(
    ("case", "compact", "rejected"),
    [
        ("HC_S1_3", plan(pick("a", "box_a_013"), place("ap", "box_a_013", "dock")), None),
        ("HC_S3_2", plan(pick("d", "box_d_017"), place("dp", "box_d_017", "staging")), None),
        (
            "HC_S9_2",
            plan(
                inspect("c", "dock"), pick("a", "box_a_042"), place("ap", "box_a_042", "dock", "c")
            ),
            [{"item": "box_a_003", "reason": "shelf level out of reach"}],
        ),
    ],
)
def test_a_correct_compact_plan_is_judged_correct(case, compact, rejected):
    assert verdict(compact, case, rejected)["ok"]


def test_a_rejection_left_out_is_judged_wrong():
    compact = plan(pick("a", "box_a_111"), place("ap", "box_a_111", "dock"))
    assert not verdict(compact, "HC_S7_2", [])["ok"]
