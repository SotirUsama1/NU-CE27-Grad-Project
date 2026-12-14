"""Checks on a compact plan before it is expanded. Each error says how to fix it, for the planner's retry.

Names, places and which robot can take a box are checked later by the DAG validator on the expanded plan.
"""

from __future__ import annotations

from collections import Counter

from stores.agents.compact.rejections import rejection_errors
from stores.agents.compact.schema import CompactPlan
from stores.agents.compact.shown import unshown_errors
from stores.agents.compact.slots import slot_errors


def compact_errors(
    plan: CompactPlan,
    free_spots: frozenset[str] = frozenset(),
    held: frozenset[str] = frozenset(),
    shown: frozenset[str] = frozenset(),
) -> list[str]:
    """``held``: boxes a robot already holds (a REPLAN, replanning/): PLACEd without a PICK first.
    ``shown``: the boxes the prompt showed (shown.py); none: not checked."""
    if plan.infeasible_reason:
        return []
    return [
        *id_errors(plan),
        *after_errors(plan),
        *order_errors(plan, held),
        *slot_errors(plan, free_spots),
        *rejection_errors(plan),
        *unshown_errors(plan, shown),
    ]


def id_errors(plan: CompactPlan) -> list[str]:
    counts = Counter(step.id for step in plan.steps)
    return [
        f"Step id {name!r} is used {n} times; give every step its own id."
        for name, n in counts.items()
        if n > 1
    ]


def after_errors(plan: CompactPlan) -> list[str]:
    ids = {step.id for step in plan.steps}
    errors = []
    for step in plan.steps:
        for name in step.after:
            if name == step.id:
                errors.append(
                    f"{step.do} {step.id!r} waits for itself; remove {name!r} from its after."
                )
            elif name not in ids:
                errors.append(f"{step.do} {step.id!r} waits for {name!r}, which is not a step id.")
    return errors


def order_errors(plan: CompactPlan, held: frozenset[str] = frozenset()) -> list[str]:
    """Per box, in list order: PICK, PLACE, PICK, PLACE... and the box ends on a PLACE."""
    holding = dict.fromkeys(held, "(held now)")  # box -> id of the PICK that holds it
    errors = []
    for step in plan.steps:
        if step.box is None:
            continue
        if step.do == "PICK" and step.box in holding:
            errors.append(
                f"PICK {step.id!r} takes {step.box} again before it is placed; add a PLACE first."
            )
        elif step.do == "PLACE" and step.box not in holding:
            errors.append(
                f"PLACE {step.id!r} puts down {step.box}, but no earlier step picks it up."
            )
        if step.do == "PICK":
            holding[step.box] = step.id
        else:
            holding.pop(step.box, None)
    errors += [
        f"{box} is picked by {pick!r} but never placed; add a PLACE."
        for box, pick in holding.items()
    ]
    return errors
