"""C6 US2 AC4: each compact-plan rule rejects its mistake and accepts the correct plan."""

import pytest
from compact_plans import EASY, pick, place, plan
from pydantic import ValidationError

from stores.agents.compact import CompactPlan, compact_errors


def errors(*steps: dict) -> str:
    return " ".join(compact_errors(plan(*steps)))


def test_correct_plans_have_no_errors():
    for compact in EASY.values():
        assert compact_errors(compact) == []


def test_two_robot_exchange_is_accepted():
    assert not errors(
        pick("a", "box_a_037"),
        pick("d", "box_d_006"),
        place("ap", "box_a_037", "slot:box_d_006", "d"),
        place("dp", "box_d_006", "slot:box_a_037", "a"),
    )


def test_one_robot_exchange_through_a_free_spot_is_accepted():
    assert not errors(
        pick("a", "box_a_037"),
        place("ab", "box_a_037", "zone_a"),
        pick("d", "box_d_006", "ab"),
        place("dp", "box_d_006", "slot:box_a_037"),
        pick("a2", "box_a_037", "dp"),
        place("ap", "box_a_037", "slot:box_d_006"),
    )


@pytest.mark.parametrize(
    ("steps", "expected"),
    [
        ((pick("a", "box_a_037"), place("a", "box_a_037", "dock")), "used 2 times"),
        ((pick("a", "box_a_037", "nope"), place("ap", "box_a_037", "dock")), "not a step id"),
        ((pick("a", "box_a_037", "a"), place("ap", "box_a_037", "dock")), "waits for itself"),
        ((place("ap", "box_a_037", "dock"),), "no earlier step picks it up"),
        ((pick("a", "box_a_037"),), "never placed"),
        (
            (pick("a", "box_a_037"), pick("b", "box_a_037"), place("ap", "box_a_037", "dock")),
            "again before",
        ),
        (
            (
                pick("a", "box_a_037"),
                pick("d", "box_d_006"),
                place("ap", "box_a_037", "slot:box_d_006"),
                place("dp", "box_d_006", "dock"),
            ),
            "add 'd' to its after",
        ),
        (
            (pick("a", "box_a_037"), place("ap", "box_a_037", "slot:box_d_006")),
            "no step picks box_d_006",
        ),
    ],
)
def test_each_rule_rejects_its_mistake(steps, expected):
    assert expected in errors(*steps)


@pytest.mark.parametrize(
    "step",
    [
        {"id": "x", "do": "PICK"},
        {"id": "x", "do": "PICK", "box": "b", "at": "dock"},
        {"id": "x", "do": "PLACE", "box": "b"},
        {"id": "x", "do": "INSPECT", "at": "dock", "box": "b"},
        {"id": "x", "do": "LIFT", "box": "b"},
        {"id": "x", "do": "PICK", "box": "b", "robot": "husky1"},
    ],
)
def test_schema_rejects_wrong_fields(step):
    with pytest.raises(ValidationError):
        CompactPlan.model_validate({"summary": "s", "steps": [step]})
