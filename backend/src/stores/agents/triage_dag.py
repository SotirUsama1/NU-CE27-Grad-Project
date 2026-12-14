"""Supervisory triage of a DAG mission's failure by the LLM, with the mission's text, plan, tasks and fleet
(split out of supervisory.py): a decision, or a PATCH_DAG checked by dag_recovery.validate_patch, two tries."""

from __future__ import annotations

from stores.agents.clear_way import MOVES, TriageDecision, move_outcome
from stores.agents.dag_recovery import validate_patch
from stores.agents.interpretation import extract_json, get_planning_world_state
from stores.agents.prompts import build_supervisory_messages
from stores.agents.replanning import escalate, is_compact, replan_outcome
from stores.agents.state import Decision


async def triage_dag(db, llm, topo, redis_client, mission, failure, attempts, budget) -> dict:
    tasks = await db.list_mission_tasks(mission["id"])
    fleet, blocked = await get_planning_world_state(db, redis_client)
    plan = dict(mission["plan"])
    history = plan.pop("supervisory_history", [])[-5:]
    context = {
        "text": mission["text"],
        "plan": plan,
        "tasks": tasks,
        "fleet_state": fleet,
        "quarantined_nodes": blocked,
        "supervisory_history": history,
    }
    errors: list[str] = []
    for attempt in (1, 2):
        try:
            messages = build_supervisory_messages(
                failure, attempts, budget, mission_context=context, validation_feedback=errors
            )
            response = await llm.ainvoke(messages)
            decision = TriageDecision.model_validate(extract_json(response.content))
            if decision.decision in MOVES:  # CLEAR_WAY / WAIT: a RETRY with task params
                outcome, errors = move_outcome(decision, failure, history)
                if outcome is not None:
                    return outcome
                continue
            # a permanent failure (drive_failure.PERMANENT) can never pass as it is: a RETRY becomes a REPLAN
            permanent = bool((failure.get("values") or {}).get("permanent"))
            if decision.decision == Decision.REPLAN or (permanent and decision.decision == "RETRY"):
                if is_compact(tasks):
                    why = (decision.reason, history, permanent)
                    return await replan_outcome(
                        db, llm, topo, mission, tasks, failure, fleet, blocked, *why
                    )
                if permanent:
                    return escalate(f"{decision.reason} (permanent failure, no replan)", history)
            if decision.decision != Decision.PATCH_DAG:
                return {
                    "decision": decision.decision,
                    "decision_reason": decision.reason,
                    "supervisory_history": history,
                }
            if decision.patch is None:
                errors = ["PATCH_DAG requires a patch object."]
                continue
            patch, errors = validate_patch(
                decision.patch, mission, tasks, failure, topo, fleet, blocked
            )
            if patch is not None:
                return {
                    "decision": Decision.PATCH_DAG,
                    "decision_reason": decision.reason,
                    "dag_patch": patch,
                    "validation_attempts": attempt,
                    "validation_errors": [],
                    "supervisory_history": history,
                }
        except Exception as exc:  # noqa: BLE001 - malformed output or transport failure
            errors = [f"Could not validate supervisory response: {exc}"]
    return {
        "decision": Decision.ESCALATE,
        "decision_reason": "No valid recovery patch: " + " ".join(errors),
        "validation_attempts": 2,
        "validation_errors": errors,
        "supervisory_history": history,
    }
