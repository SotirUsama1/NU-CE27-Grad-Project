"""A compact plan may name only boxes its prompt showed (docs/plans/PLAN.md #12): the places list, the box facts
and the boxes the robots hold. S9 2026-12-14: the planner wrote box_a_007 for A-037 (its own step ids said a037);
A-007 exists, so only this check catches the slip, with the nearest shown id as a hint for the retry."""

from __future__ import annotations

from difflib import get_close_matches

from helpers.live_state import LiveState
from stores.agents.compact.expand import SLOT
from stores.agents.compact.schema import CompactPlan


def shown_boxes(
    summary: dict[str, dict], facts: list[dict] | None, live: LiveState | None
) -> frozenset[str]:
    ids = {box["id"] for zone in summary.values() for box in zone.get("boxes") or []}
    ids |= {fact["id"] for fact in facts or []}
    ids |= {box for boxes in (live.held.values() if live else ()) for box in boxes}
    return frozenset(ids)


def unshown_errors(plan: CompactPlan, shown: frozenset[str]) -> list[str]:
    """None when nothing was shown (a caller with no prompt, e.g. a test)."""
    if not shown:
        return []
    named = [step.box for step in plan.steps if step.box]
    named += [step.at.removeprefix(SLOT) for step in plan.steps if (step.at or "").startswith(SLOT)]
    errors = []
    for box in dict.fromkeys(named):
        if box not in shown:
            near = get_close_matches(box, sorted(shown), n=1)
            hint = f" Did you mean {near[0]}?" if near else ""
            errors.append(
                f"{box} is not a box shown above; use only box ids from the places list or the box "
                f"facts.{hint}"
            )
    return errors
