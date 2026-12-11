"""How a rejected planner answer is shown back to the planner on its retry."""

from __future__ import annotations


def compact_candidate(candidate: object) -> str:
    """The previous planner answer, one step per line (key TYPE target group <- depends_on item=...)."""
    steps = candidate.get("steps") if isinstance(candidate, dict) else None
    if not isinstance(steps, list):
        return "(your previous answer could not be read as a plan)"
    if not steps:
        reason = candidate.get("infeasible_reason") if isinstance(candidate, dict) else None
        return f"(no steps; infeasible_reason: {reason!r})"
    lines = []
    for step in steps:
        if not isinstance(step, dict):
            lines.append(f"  {step!r}")
            continue
        raw = step.get("params")
        params: dict = raw if isinstance(raw, dict) else {}
        item = f" item={params['item']}" if params.get("item") else ""
        lines.append(
            f"  {step.get('step_key')} {step.get('primitive_type')} {step.get('target_node')}"
            f" group={step.get('affinity_group')} cap={step.get('required_capability')}"
            f" <- {step.get('depends_on') or []}{item}"
        )
    return "\n".join(lines)


def unique_errors(errors: list[str]) -> list[str]:
    return list(dict.fromkeys(error.strip() for error in errors if error and error.strip()))
