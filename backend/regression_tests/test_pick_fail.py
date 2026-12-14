"""C6 US7 (T019) and S7/S8 grading: a failed pick reaches the supervisory step; M0+ rejects and retries by rule."""

import asyncio
import json

from benchmarks.evaluate.plan_checks import plan_verdict, resolve_choice
from benchmarks.expectations import EXPECTATIONS
from benchmarks.faults import FaultDispatcher
from benchmarks.rules.message import Brief
from benchmarks.rules.plan import plan
from benchmarks.rules.planner import RulePlanner, triage
from benchmarks.scenarios.ladder_f5 import PICK_FAILS

CAN, NONE = {"robots_that_can_carry": ["husky1"]}, {"robots_that_can_carry": []}
FACTS = {"box_a_037": {"id": "box_a_037", **CAN}, "box_c_004": {"id": "box_c_004", **NONE}}


def test_the_first_pick_fails_once_with_its_reason() -> None:
    dispatcher = FaultDispatcher.__new__(FaultDispatcher)
    dispatcher.fault, dispatcher.pick_failed = PICK_FAILS, False
    load = {"id": "t", "primitive_type": "WAIT_FOR_LOAD", "target_node": "box_a_037"}
    failed = dispatcher._pick_failure(load)
    assert failed is not None and not failed.success and failed.action == "pick"
    assert failed.values["reason"].startswith("NOT_REACHABLE")
    assert dispatcher._pick_failure(load) is None
    assert dispatcher._pick_failure({**load, "primitive_type": "NAVIGATE_TO"}) is None


def test_the_rule_supervisor_retries_then_escalates() -> None:
    assert triage({"attempts": 0, "max_retries": 2})["decision"] == "RETRY"
    assert triage({"attempts": 2, "max_retries": 2})["decision"] == "ESCALATE"
    context = json.dumps({"failure_context": {}, "attempts": 0, "max_retries": 2})
    answer = asyncio.run(RulePlanner().ainvoke([("system", "x"), ("user", context)]))
    assert json.loads(answer.content)["decision"] == "RETRY"


def test_m0_plus_plans_the_movable_box_and_rejects_the_other() -> None:
    answer = plan(Brief("Send A-037 and C-004 to the truck.", FACTS))
    assert answer["rejected"] == [{"item": "box_c_004", "reason": "no robot can carry it"}]
    assert {step["box"] for step in answer["steps"]} == {"box_a_037"}


def steps_moving(box: str) -> list[dict]:
    return [
        {
            "step_key": "l",
            "primitive_type": "WAIT_FOR_LOAD",
            "target_node": box,
            "params": {"item": box},
        },
        {
            "step_key": "u",
            "primitive_type": "WAIT_FOR_UNLOAD",
            "target_node": "dock",
            "params": {"item": box},
        },
    ]


def test_a_choice_is_judged_on_the_box_the_plan_moves() -> None:
    expectation = EXPECTATIONS["S8_1"]
    assert resolve_choice(steps_moving("box_d_006"), expectation).deliveries == (
        ("box_d_006", "dock"),
    )
    assert resolve_choice(steps_moving("box_d_006"), expectation).forbidden == ("box_a_037",)


def test_a_plan_that_forgets_to_name_the_rejected_box_fails() -> None:
    verdict = plan_verdict(steps_moving("box_a_037"), EXPECTATIONS["S7_1"], rejected=[])
    assert verdict["checks"]["rejected:box_c_004"] is False
    named = [{"item": "box_c_004", "reason": "out of reach"}]
    assert plan_verdict(steps_moving("box_a_037"), EXPECTATIONS["S7_1"], named)["checks"][
        "rejected:box_c_004"
    ]
