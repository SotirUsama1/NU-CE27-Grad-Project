"""Compact plans shared by the C6 compact-plan tests: builders and the four EASY cases as decisions only."""

from stores.agents.compact import CompactPlan


def plan(*steps: dict) -> CompactPlan:
    return CompactPlan.model_validate({"summary": "test", "steps": list(steps)})


def pick(id_, box, *after):
    return {"id": id_, "do": "PICK", "box": box, "after": list(after)}


def place(id_, box, at, *after):
    return {"id": id_, "do": "PLACE", "box": box, "at": at, "after": list(after)}


def inspect(id_, at, *after):
    return {"id": id_, "do": "INSPECT", "at": at, "after": list(after)}


# The four EASY cases written as compact plans: the decisions only.
EASY = {
    "EASY_SIMPLE": plan(pick("a", "box_a_037"), place("ap", "box_a_037", "dock")),
    "EASY_PARALLEL": plan(
        inspect("check", "dock"),
        pick("d", "box_d_006"),
        place("dp", "box_d_006", "dock"),
        pick("a", "box_a_037"),
        place("ap", "box_a_037", "dock", "check"),
    ),
    "EASY_PARALLEL_TRUCK_GATE": plan(
        inspect("check", "dock"),
        pick("d", "box_d_006"),
        place("dp", "box_d_006", "dock", "check"),
        pick("a", "box_a_037"),
        place("ap", "box_a_037", "dock"),
    ),
    "EASY_SEQUENTIAL": plan(
        inspect("check", "box_a_009"),
        pick("a", "box_a_037", "check"),
        place("ap", "box_a_037", "dock"),
    ),
}
