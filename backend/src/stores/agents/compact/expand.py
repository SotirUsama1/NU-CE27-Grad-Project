"""Expand a compact plan into today's primitive steps, as the dict form of PlannedMissionDAG.

PICK b       -> NAVIGATE_TO b, WAIT_FOR_LOAD b
PLACE b at X -> NAVIGATE_TO X, WAIT_FOR_UNLOAD X      (X = "slot:<box>" means the spot that box sat on)
INSPECT X    -> NAVIGATE_TO X, INSPECT_ZONE X

Each box is one affinity group and its PICKs and PLACEs follow each other in list order. Each inspection is its
own group. `after` on a step delays its first move: on a PLACE that is the loaded trip, so the pickup is free.
"""

from __future__ import annotations

from helpers.box_place import stands_at
from stores.agents.compact.schema import CompactPlan, CompactStep

NAV, LOAD, UNLOAD, CHECK = "NAVIGATE_TO", "WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD", "INSPECT_ZONE"
CARRY = "CARRY"  # from a platform that holds cargo (helpers.fleet_parts)
SCOUT = "INSPECT"
SLOT = "slot:"
LAST = {"PICK": "load", "PLACE": "unload", "INSPECT": "check"}


def place_node(at: str) -> str:
    return at.removeprefix(SLOT)


def end_key(step: CompactStep) -> str:
    """The primitive step that finishes a compact step: what an `after` on it waits for."""
    return f"{step.id}_{LAST[step.do]}"


def primitive(key, kind, node, after, group, capability, **params) -> dict:
    return {
        "step_key": key,
        "primitive_type": kind,
        "target_node": node,
        "required_capability": capability,
        "affinity_group": group,
        "depends_on": list(after),
        "params": params,
    }


def expand_steps(
    plan: CompactPlan, moved: dict[str, str] | None = None, loaded: dict[str, str] | None = None
) -> list[dict]:
    """``moved``: box -> the node an earlier mission put it down at (helpers.live_state); a PICK goes there.
    ``loaded``: box -> the completed load step of a box a robot holds (a REPLAN); its PLACE waits for it."""
    ends = {step.id: end_key(step) for step in plan.steps}
    where = dict(moved or {})  # box -> where it stands now, off its own spot
    previous = dict(loaded or {})  # box -> the end of its latest PICK or PLACE
    out: list[dict] = []
    for step in plan.steps:
        go, waits = f"{step.id}_go", [ends[name] for name in step.after if name in ends]
        # the schema guarantees the fields each command needs
        box, at = step.box or "", step.at or ""
        if step.do == "INSPECT":
            group = f"inspect_{step.id}"
            out += [primitive(go, NAV, at, waits, group, SCOUT)]
            out += [primitive(ends[step.id], CHECK, at, [go], group, SCOUT)]
            continue
        group, chain = f"cargo_{box}", [previous[box]] if box in previous else []
        kind, node = (LOAD, where.get(box, box)) if step.do == "PICK" else (UNLOAD, place_node(at))
        if step.do == "PLACE":
            where[box] = node
        out += [primitive(go, NAV, node, chain + waits, group, CARRY)]
        mark = stands_at(box, node) if step.do == "PICK" else {}
        out += [primitive(ends[step.id], kind, node, [go], group, CARRY, item=box, **mark)]
        previous[box] = ends[step.id]
    return out


def why_no_steps(plan: CompactPlan) -> str | None:
    """Why the plan has no steps, for the person: the planner may put it in "rejected" or the summary (H06, H18)."""
    if plan.infeasible_reason or plan.steps:
        return plan.infeasible_reason
    return " ".join(rejection.reason for rejection in plan.rejected) or plan.summary


def expand_plan(plan: CompactPlan, moved: dict[str, str] | None = None) -> dict:
    """PlannedMissionDAG fields; an infeasible plan keeps its reason and gets no steps."""
    return {
        "mission_summary": plan.summary,
        "infeasible_reason": why_no_steps(plan),
        "contingency_rules": [],
        "rejected": [rejection.model_dump() for rejection in plan.rejected],
        "steps": [] if plan.infeasible_reason else expand_steps(plan, moved),
    }
