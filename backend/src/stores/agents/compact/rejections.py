"""A rejected box must be one no robot can carry (C6 US6 AC2): the reason is a fleet fact the backend checks."""

from __future__ import annotations

from stores.agents.compact.carriers import carriers
from stores.agents.compact.schema import CompactPlan


def rejection_errors(plan: CompactPlan) -> list[str]:
    planned = {step.box for step in plan.steps if step.box}
    errors = []
    for rejection in plan.rejected:
        box = rejection.item
        able = [robot for robot, why in carriers(box).items() if not why]
        if box in planned:
            errors.append(f"{box} is both rejected and planned; keep only one.")
        elif not carriers(box):
            errors.append(
                f"Rejected {box!r} is not a box id from the box facts; reject only those."
            )
        elif able:
            errors.append(
                f"{box} is rejected, but {', '.join(able)} can carry it; plan it instead."
            )
    return errors
