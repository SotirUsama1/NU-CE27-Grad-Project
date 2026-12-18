"""The hard missions (docs/plans/hard-40.md): the answers fit the warehouse, and the judge accepts only them."""

import pytest

from benchmarks.evaluate.final_boxes import judge
from benchmarks.expectations.hard40 import ANSWERS, Answer, swap, to
from benchmarks.scenarios import ALL_SCENARIOS
from helpers.box_catalog import box_catalog
from helpers.config import get_settings
from stores.agents.compact.carriers import carriers

BY_ID = {scenario.id: scenario for scenario in ALL_SCENARIOS}
A, B, C = "box_a_037", "box_a_042", "box_d_006"


def trip(box, node, start):
    """A finished load and unload: picked at ``start``, put down one second later."""
    times = {"claimed_at": f"2026-12-16T10:00:{start:02}"}
    return [
        {"primitive_type": kind, "item": box, "target_node": target, "status": "COMPLETED"}
        | times
        | {"completed_at": f"2026-12-16T10:00:{start + later:02}"}
        for kind, target, later in (("WAIT_FOR_LOAD", box, 0), ("WAIT_FOR_UNLOAD", node, 1))
    ]


def test_every_hard_mission_has_an_answer_and_runs_only_when_named():
    assert len(ANSWERS) == 40
    assert all(BY_ID[case].opt_in for case in ANSWERS)


@pytest.mark.parametrize("case", [case for case, answer in ANSWERS.items() if not answer.reject])
def test_a_robot_can_carry_every_box_that_has_to_move(case, monkeypatch):
    monkeypatch.setattr(get_settings(), "FIXED_BOXES_UNPICKABLE", True)
    answer = ANSWERS[case]
    boxes = {box for box, _ in answer.final} | {b for _, pool, _ in answer.pools for b in pool}
    assert boxes <= set(box_catalog())
    assert not [box for box in boxes if all(carriers(box).values())]


def test_boxes_in_their_places_are_right_and_a_missing_or_extra_one_is_not():
    answer = Answer(final=swap((A, C)))
    rows = trip(A, C, 1) + trip(C, A, 3)
    assert judge(answer, "COMPLETED", rows, None) == []
    assert judge(answer, "COMPLETED", rows[:2], None)
    assert judge(answer, "ESCALATED", rows, None)
    assert judge(answer, "COMPLETED", rows + trip(B, "dock", 5), None) == [f"{B} should not move"]


def test_a_pool_asks_for_the_exact_number():
    answer = Answer(pools=((1, (A, B), "dock"),))
    assert judge(answer, "COMPLETED", trip(B, "dock", 1), None) == []
    assert judge(answer, "COMPLETED", trip(A, "dock", 1) + trip(B, "dock", 3), None)


def test_order_is_the_order_of_arrival():
    answer = to("dock", A, B, order=((A, B),), pick_after=((A, B),))
    assert judge(answer, "COMPLETED", trip(A, "dock", 1) + trip(B, "dock", 5), None) == []
    assert len(judge(answer, "COMPLETED", trip(A, "dock", 5) + trip(B, "dock", 1), None)) == 2


def test_a_held_box_stays_on_its_robot_and_a_person_is_called():
    answer = Answer(held=(A,), ends=("ESCALATED",))
    assert judge(answer, "ESCALATED", trip(A, "dock", 1)[:1], None) == []
    assert judge(answer, "COMPLETED", trip(A, "dock", 1)[:1], None) == ["ended COMPLETED"]
    assert judge(answer, "ESCALATED", trip(A, "dock", 1), None) == [f"{A} is not on its robot"]
    assert judge(answer, "ESCALATED", [], None) == [f"{A} is not on its robot"]


def test_a_rejection_needs_the_right_reason_and_no_moved_box():
    answer = Answer(reject=("kitchen",))
    assert judge(answer, "REJECTED", [], "There is no Kitchen here") == []
    assert judge(answer, "REJECTED", [], "invalid JSON")
    assert judge(answer, "COMPLETED", trip(A, "dock", 1), None)
