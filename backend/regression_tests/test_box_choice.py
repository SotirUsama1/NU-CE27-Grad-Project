"""Another box the mission's text offers takes the place of one whose pick failed (hard-40 H27)."""

import pytest

from benchmarks.scenarios.hard40_texts import TEXTS
from stores.agents.box_choice import not_replaced, offered, without_rejection
from stores.agents.compact.schema import CompactPlan

A032, A037, A042, A111 = "box_a_032", "box_a_037", "box_a_042", "box_a_111"


@pytest.mark.parametrize(
    ("text", "failed", "boxes"),
    [
        (TEXTS["H27"], A032, {A042}),
        (TEXTS["H27"], A042, {A032}),
        ("Take A-032, A-037 or A-042 to the dock.", A032, {A037, A042}),
        (TEXTS["H19"], A111, {A042}),
        ("Take A-032 and A-042 to the dock.", A032, set()),
        ("Take A-032 to the dock or staging, then A-042.", A042, set()),
        (TEXTS["H01"], A037, set()),
    ],
)
def test_the_boxes_a_text_offers(text, failed, boxes):
    assert offered(text, failed) == boxes


def step(kind, box, node, status="PENDING"):
    row = {"id": f"{box}{kind}", "primitive_type": kind, "target_node": node, "status": status}
    return row | {"affinity_group": f"cargo_{box}", "params": {"item": box}}


def left(text, dock="dock", loaded="FAILED", extra=()):
    old = [step("WAIT_FOR_LOAD", A032, A032, loaded), step("WAIT_FOR_UNLOAD", A032, "dock")]
    new = [step("WAIT_FOR_LOAD", A042, A042), step("WAIT_FOR_UNLOAD", A042, dock)]
    failure = {"task_id": old[loaded == "COMPLETED"]["id"]}
    return len(not_replaced(text, [*old, *extra], failure, old, new))


def test_only_an_offered_box_to_the_same_place_replaces_the_failed_one():
    assert left(TEXTS["H27"]) == 0
    assert left(TEXTS["H27"], dock="staging") == 2
    assert left(TEXTS["H27"], loaded="COMPLETED") == 2  # held by its robot
    assert left("Take A-032 to the dock.") == 2
    assert left(TEXTS["H27"], extra=[step("WAIT_FOR_LOAD", A042, A042)]) == 2  # has its own job


def test_the_given_up_box_may_be_rejected_in_a_replan():
    rejected = [{"item": A032, "reason": "NOT_REACHABLE"}, {"item": A111, "reason": "fixed"}]
    plan = CompactPlan.model_validate({"summary": "s", "rejected": rejected})
    assert [r.item for r in without_rejection(plan, A032).rejected] == [A111]
