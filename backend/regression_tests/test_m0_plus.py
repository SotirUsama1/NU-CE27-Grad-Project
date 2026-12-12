"""C6 T016: M0+, the rule planner of the benchmark, answers in the compact format from the planner's message."""

import asyncio
import json

from benchmarks.rules import RulePlanner
from benchmarks.rules.message import Brief, read_brief
from benchmarks.rules.plan import plan

CAN = {"robots_that_can_carry": ["husky1"]}
FACTS = {
    "box_a_037": {"id": "box_a_037", **CAN},
    "box_d_006": {"id": "box_d_006", "rack": "rack_d1_0", "shelf_level": 2, **CAN},
    "box_d_001": {
        "id": "box_d_001",
        "rack": "rack_d1_0",
        "shelf_level": 2,
        "robots_that_can_carry": [],
    },
    "box_c_001": {"id": "box_c_001", "robots_that_can_carry": []},
}


def steps(text: str) -> list[dict]:
    return plan(Brief(text, FACTS))["steps"]


def test_a_named_box_goes_to_the_place_after_it() -> None:
    assert [(s["do"], s.get("at")) for s in steps("Take A-037 to the dock.")] == [
        ("PICK", None),
        ("PLACE", "dock"),
    ]


def test_a_described_box_is_one_a_robot_can_carry() -> None:
    picked = {
        s["box"] for s in steps("Take a box from level 2 of rack D1-0 to the delivery truck.")
    }
    assert picked == {"box_d_006"}


def test_a_choice_takes_the_box_a_robot_can_carry() -> None:
    assert {s["box"] for s in steps("The truck needs C-001 or A-037.")} == {"box_a_037"}


def test_may_collect_now_gates_the_place_and_only_after_gates_the_pick() -> None:
    now = steps(
        "Take A-037 to the dock. Have a scout check the dock; it may be collected now, but waits for it."
    )
    assert [s for s in now if s.get("after")] == [s for s in now if s["do"] == "PLACE"]
    later = steps(
        "First have the scout inspect box D-006. Only after that, take A-037 to the dock."
    )
    assert later[0] == {"id": "check_1", "do": "INSPECT", "at": "box_d_006"}
    assert [s["do"] for s in later if s.get("after")] == ["PICK"]


def test_a_swap_places_each_box_after_the_other_pick() -> None:
    swap = {s["id"]: s for s in steps("Swap the places of A-037 and D-006.")}
    assert swap["a_put"]["at"] == "slot:box_d_006" and swap["a_put"]["after"] == ["b_pick"]


def test_nothing_movable_is_infeasible_with_the_reason() -> None:
    assert "box_c_001" in plan(Brief("Send C-001 to the truck.", FACTS))["infeasible_reason"]


def test_the_planner_reads_the_message_the_llm_gets() -> None:
    lines = "\n".join(json.dumps(fact) for fact in FACTS.values())
    message = f"Places:\n  - dock (id: dock)\n\nFacts:\n{lines}\n\nNow:\n- (none)\n\nMission: A-037 -> dock"
    assert read_brief([("system", "x"), ("user", message)]).places == {"dock"}
    answer = json.loads(asyncio.run(RulePlanner().ainvoke([("user", message)])).content)
    assert answer["steps"][1] == {
        "id": "box_a_037_put",
        "do": "PLACE",
        "box": "box_a_037",
        "at": "dock",
    }
