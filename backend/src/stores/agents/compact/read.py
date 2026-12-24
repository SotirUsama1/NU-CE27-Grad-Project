"""Read the planner's compact answer into the state the validator expects (docs/plans/C6-planning-v2, T009).

A schema error is stage "schema", a broken rule is stage "validator", as for the full DAG format; the errors go
back to the planner for its retry. The compact answer itself is kept for the retry prompt.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from stores.agents.compact.expand import expand_plan
from stores.agents.compact.rules import compact_errors
from stores.agents.compact.schema import CompactPlan

COMPACT = "compact"  # the planner prompt variant whose answers are compact plans


def schema_errors(exc: ValidationError) -> list[str]:
    return [
        f"{'.'.join(map(str, error['loc'])) or 'plan'}: {error['msg']}"
        for error in exc.errors(include_url=False, include_input=False)
    ]


def read_compact(
    data: dict,
    free_spots: frozenset[str] = frozenset(),
    moved: dict[str, str] | None = None,
    shown: frozenset[str] = frozenset(),
    more: Callable[[CompactPlan], list[str]] = lambda plan: [],
) -> dict[str, Any]:
    """State update for a compact answer: the expanded DAG, or the errors and their stage. ``free_spots``: box
    spots no box stands on now, where a PLACE may go without a PICK from them; ``moved``: box -> where an earlier
    mission put it (both helpers.live_state); ``shown``: the boxes the prompt showed (compact/shown.py);
    ``more``: the caller's own checks (compact/exchange.py)."""
    try:
        plan = CompactPlan.model_validate(data)
    except ValidationError as exc:
        errors, stage = schema_errors(exc), "schema"
    else:
        errors = [*compact_errors(plan, free_spots, shown=shown), *more(plan)]
        stage = "validator"
        if not errors:
            return {
                "dag_candidate": expand_plan(plan, moved),
                "compact_candidate": data,
                "planning_error": None,
                "planning_failure": None,
            }
    return {
        "dag_candidate": None,
        "compact_candidate": data,
        "planning_error": " ".join(errors),
        "planning_failure": {"stage": stage},
    }
