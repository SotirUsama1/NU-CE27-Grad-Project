"""Expand a compact plan into today's primitive steps, as the dict form of PlannedMissionDAG.

PICK b       -> NAVIGATE_TO b, WAIT_FOR_LOAD b
PLACE b at X -> NAVIGATE_TO X, WAIT_FOR_UNLOAD X      (X = "slot:<box>" means the spot that box sat on)
INSPECT X    -> NAVIGATE_TO X, INSPECT_ZONE X

Each box is one affinity group and its PICKs and PLACEs follow each other in list order. Each inspection is its
own group. `after` on a step delays its first move: on a PLACE that is the loaded trip, so the pickup is free.
"""

from __future__ import annotations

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


def expand_steps(plan: CompactPlan) -> list[dict]:
    ends = {step.id: end_key(step) for step in plan.steps}
    previous: dict[str, str] = {}  # box -> the end of its latest PICK or PLACE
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
        kind, node = (LOAD, box) if step.do == "PICK" else (UNLOAD, place_node(at))
        out += [primitive(go, NAV, node, chain + waits, group, CARRY)]
        out += [primitive(ends[step.id], kind, node, [go], group, CARRY, item=box)]
        previous[box] = ends[step.id]
    return out


def expand_plan(plan: CompactPlan) -> dict:
    """PlannedMissionDAG fields; an infeasible plan keeps its reason and gets no steps."""
    return {
        "mission_summary": plan.summary,
        "infeasible_reason": plan.infeasible_reason,
        "contingency_rules": [],
        "steps": [] if plan.infeasible_reason else expand_steps(plan),
    }
