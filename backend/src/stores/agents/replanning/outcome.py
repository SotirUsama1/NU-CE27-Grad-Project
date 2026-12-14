"""What a supervisory REPLAN becomes (called by triage_dag.py): the planner's new plan as a PATCH_DAG, else a
RETRY of the failed step, or an ESCALATE when the failure is permanent (a retry can never pass)."""

from __future__ import annotations

from stores.agents.replanning.planner import replan_compact
from stores.agents.state import Decision


def escalate(reason: str, history: list) -> dict:
    return {
        "decision": Decision.ESCALATE,
        "decision_reason": reason,
        "supervisory_history": history,
    }


async def replan_outcome(
    db, llm, topo, mission, tasks, failure, fleet, blocked, reason, history, permanent=False
):
    """A REPLAN: the planner's new plan for the work still to do as a PATCH_DAG; else a RETRY of the step, or an
    ESCALATE when the failure is permanent (a retry can never pass)."""
    patch, errors = await replan_compact(db, llm, topo, mission, tasks, failure, fleet, blocked)
    if patch is None and permanent:
        return escalate(
            f"{reason} (permanent failure, replan not valid: {' '.join(errors)})", history
        )
    if patch is None:
        reason = f"{reason} (replan not valid, retrying: {' '.join(errors)})"
        return {
            "decision": Decision.RETRY,
            "decision_reason": reason,
            "supervisory_history": history,
        }
    return {
        "decision": Decision.PATCH_DAG,
        "decision_reason": f"REPLAN: {reason}",
        "dag_patch": patch,
        "supervisory_history": history,
    }
