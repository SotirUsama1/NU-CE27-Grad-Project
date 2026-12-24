"""Boxes that go to each other's spots (X to Y's, Y to Z's, Z to X's) when the plan is asked again.

H03, 2026-12-24: the first plan was right in 9 of 9 runs, but needed three carriers and there are two. Told only "a
free spot in between" (cargo_holding.py), the planner wrote a new plan with the circle turned round in 4 of 9, and in
Gazebo it put the box down at home, in front of the next shelf: Nav2 found no way. So the retry now gets the
places its own first plan ends at and an order that works; a plan that changes them goes back. The place for a box
in between: temporary_place.py.
"""

from __future__ import annotations

from stores.agents.cargo_holding import FREE_SPOT, label
from stores.agents.compact.expand import SLOT
from stores.agents.compact.schema import CompactPlan
from stores.agents.compact.temporary_place import distance, open_places


def targets(answer: dict | None) -> dict[str, str]:
    """box -> where the compact answer puts it last."""
    steps = answer.get("steps") if isinstance(answer, dict) else None
    return {
        step["box"]: step["at"]
        for step in steps or []
        if isinstance(step, dict)
        and step.get("do") == "PLACE"
        and step.get("box")
        and step.get("at")
    }


def circles(ends: dict[str, str]) -> list[list[str]]:
    """The groups of boxes that end on each other's spots, each in order: a box, the box whose spot it takes..."""
    found, seen = [], set()
    for start in ends:
        path, box = [], start
        while box in ends and box not in path and box not in seen:
            path.append(box)
            box = ends[box].removeprefix(SLOT)
        if box in path and len(path) > 1:
            found.append(path[path.index(box) :])
        seen.update(path)
    return found


def advice(ends: dict[str, str], errors: list[str], nodes: dict, taken=frozenset()) -> list[str]:
    """For the retry: where the boxes of a refused exchange must end, and an order one robot can do."""
    lines = []
    for circle in circles(ends):
        if not any(FREE_SPOT in e and all(label(box) in e for box in circle) for e in errors):
            continue
        pairs = [
            (distance(nodes, box, place), box, place)
            for box in circle
            for place in open_places(nodes, taken)
        ]
        _, first, place = min(
            pairs, default=(0, circle[0], "<a free place away from these shelves>")
        )
        at = circle.index(first)
        # each goes to the spot the one before it left
        rest = [*reversed(circle[:at]), *reversed(circle[at + 1 :])]
        moves = [
            f"{first} at {place}",
            *(f"{box} at {ends[box]}" for box in rest),
            f"{first} at {ends[first]}",
        ]
        keep = ", ".join(f"{box} at {ends[box]}" for box in circle)
        lines.append(
            f"Your plan's end places are right, keep them: {keep}. An order that works: PICK and PLACE "
            f"{', then '.join(moves)}; each PICK waits for the PLACE before it."
        )
    return lines


def changed_errors(plan: CompactPlan, kept: dict[str, str]) -> list[str]:
    """``kept``: box -> end place of the exchanges of the plan that was sent back."""
    ends = targets(plan.model_dump())
    return [
        f"The mission's exchange changed: {box} must end at {at}, not at {ends.get(box)}."
        for box, at in kept.items()
        if ends.get(box) != at and not plan.infeasible_reason
    ]
