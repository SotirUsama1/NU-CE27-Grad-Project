"""C6 T014: the ladder dev texts, their expectations, and how a compact answer is judged."""

import json
from pathlib import Path

import pytest
from compact_plans import inspect, pick, place, plan

from benchmarks.evaluate.first_plan import first_plan
from benchmarks.evaluate.plan_checks import plan_verdict
from benchmarks.expectations import EXPECTATIONS, KINDS
from benchmarks.planning import ground_steps
from benchmarks.scenarios import ALL_SCENARIOS, RENAMED
from benchmarks.scenarios.ladder import TEXTS
from helpers.rack_lookup import mission_box_facts
from stores.agents.compact import expand_plan
from stores.topo.TopoGraphStore import TopoGraphStore

TOPO = TopoGraphStore(str(Path(__file__).resolve().parents[1] / "data/topo_graph.json"))
A, D = "box_a_037", "box_d_006"
S6_OK = plan(
    pick("a", A), pick("d", D), place("ap", A, f"slot:{D}", "d"), place("dp", D, f"slot:{A}", "a")
)
S9_OK = plan(
    inspect("check", "dock"),
    pick("a", A),
    place("ap", A, "dock"),
    pick("d", D),
    place("dp", D, "dock", "check"),
)


def verdict(compact, case):
    steps = ground_steps(expand_plan(compact)["steps"], TOPO.ensure_loaded())
    return plan_verdict(steps, EXPECTATIONS[case])


def test_every_kind_has_three_dev_texts_each_with_an_expectation_and_a_scenario():
    ids = {case.id for case in ALL_SCENARIOS}
    assert sorted(KINDS) == ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9"]
    for cases in KINDS.values():
        assert len(cases) == 3 and all(case in EXPECTATIONS and case in ids for case in cases)
    assert set(RENAMED.values()) <= ids and not set(RENAMED) & ids


@pytest.mark.parametrize("kind", ["S3", "S9"])
def test_the_rack_named_in_every_wording_brings_d006_into_the_facts(kind):
    for text in TEXTS[kind]:
        assert D in [fact["id"] for fact in mission_box_facts(text)], text


@pytest.mark.parametrize(
    ("case", "compact"),
    [
        ("S1_1", plan(pick("a", A), place("ap", A, "dock"))),
        ("S3_2", plan(pick("d", D), place("dp", D, "dock"))),
        ("S4_3", plan(pick("c", "box_c_107"), place("cp", "box_c_107", "dock"))),
        ("S6_1", S6_OK),
        ("S9_3", S9_OK),
    ],
)
def test_a_correct_compact_plan_is_judged_correct(case, compact):
    assert verdict(compact, case)["ok"]


def test_wrong_plans_are_judged_wrong():
    assert not verdict(plan(pick("x", "box_d_001"), place("xp", "box_d_001", "dock")), "S3_1")["ok"]
    early = plan(
        pick("a", A), pick("d", D), place("ap", A, f"slot:{D}"), place("dp", D, f"slot:{A}", "a")
    )
    result = verdict(early, "S6_2")
    assert not result["ok"] and result["exchange"]["violations"] == [
        f"{A} is put on the spot of {D} before {D} is picked up"
    ]
    ungated = plan(*S9_OK.model_dump()["steps"][:4], place("dp", D, "dock"))
    assert not verdict(ungated, "S9_1")["ok"]


def test_first_plan_expands_a_compact_answer_and_keeps_others():
    def call(answer):
        return [{"phase": "planning", "outcome": "ok", "raw_full": json.dumps(answer)}]

    compact = {"summary": "s", "steps": [{"id": "a", "do": "PICK", "box": A}]}
    assert [s["step_key"] for s in first_plan(call(compact))["steps"]] == ["a_go", "a_load"]
    old = {"steps": [{"step_key": "x", "primitive_type": "NAVIGATE_TO"}]}
    assert first_plan(call(old)) == old
    broken = {"steps": [{"id": "a", "do": "PICK"}]}
    assert first_plan(call(broken)) == broken
