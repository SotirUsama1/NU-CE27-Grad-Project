"""A PLACE on another box's spot ("slot:<box>") must wait until that box has been taken from it, unless the
spot is free already (helpers.live_state)."""

from __future__ import annotations

from stores.agents.compact.expand import SLOT
from stores.agents.compact.schema import CompactPlan, CompactStep


def ancestors(plan: CompactPlan) -> dict[str, set[str]]:
    """Every step each step waits for, directly or not: its `after` and the box's previous step."""
    direct: dict[str, set[str]] = {}
    previous: dict[str, str] = {}
    for step in plan.steps:
        direct[step.id] = set(step.after) | (
            {previous[step.box]} if step.box in previous else set()
        )
        if step.box is not None:
            previous[step.box] = step.id
    found: dict[str, set[str]] = {}
    for name, parents in direct.items():
        seen, todo = set(), list(parents)
        while todo:
            parent = todo.pop()
            if parent not in seen:
                seen.add(parent)
                todo += direct.get(parent, set())
        found[name] = seen
    return found


def first_pick(plan: CompactPlan, box: str) -> CompactStep | None:
    return next((s for s in plan.steps if s.do == "PICK" and s.box == box), None)


def slot_errors(plan: CompactPlan, free_spots: frozenset[str] = frozenset()) -> list[str]:
    waits = ancestors(plan)
    errors, filled = [], {}
    for step in plan.steps:
        if step.do != "PLACE" or not (step.at or "").startswith(SLOT):
            continue
        other = (step.at or "").removeprefix(SLOT)
        pick = first_pick(plan, other)
        if pick is None and other in free_spots:
            if other in filled:
                errors.append(
                    f"PLACE {step.id!r} and {filled[other]!r} both use the free spot of {other}."
                )
            filled.setdefault(other, step.id)
            continue
        if pick is None:
            errors.append(
                f"PLACE {step.id!r} uses the spot of {other}, but no step picks {other} up from it."
            )
        elif pick.id != step.id and pick.id not in waits[step.id]:
            errors.append(
                f"PLACE {step.id!r} puts {step.box} on the spot of {other} before {other} is taken away; "
                f"add {pick.id!r} to its after."
            )
    return errors
