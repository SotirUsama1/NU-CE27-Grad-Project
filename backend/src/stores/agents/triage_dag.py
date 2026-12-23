"""Supervisory triage of a DAG mission's failure by the LLM, with the mission's text, plan, tasks and fleet
(split out of supervisory.py): a decision, or a PATCH_DAG checked by dag_recovery.validate_patch, two tries."""

from __future__ import annotations

from stores.agents.clear_way import MOVES, TriageDecision, move_outcome
from stores.agents.dag_recovery import validate_patch
from stores.agents.handover import HANDOVER, handover_outcome
from stores.agents.interpretation import extract_json, get_planning_world_state
from stores.agents.picture_prompt import with_picture
from stores.agents.prompts import build_supervisory_messages
from stores.agents.replanning import escalate, is_compact, replan_outcome
from stores.agents.reroute import reroute_outcome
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

    async def replan(reason: str, permanent: bool) -> dict:
        why = (reason, history, permanent)
        return await replan_outcome(db, llm, topo, mission, tasks, failure, fleet, blocked, *why)

    # a permanent failure (drive_failure.PERMANENT) can never pass as it is: a RETRY becomes a REPLAN
    permanent = bool((failure.get("values") or {}).get("permanent"))
    refused = None  # the reason of a patch that was not valid and keeps its robot in service
    errors: list[str] = []
    for attempt in (1, 2):
        try:
            messages = build_supervisory_messages(
                failure, attempts, budget, mission_context=context, validation_feedback=errors
            )
            messages = await with_picture(messages, llm, redis_client, failure)
            response = await llm.ainvoke(messages)
            decision = TriageDecision.model_validate(extract_json(response.content))
            if decision.decision in ("REROUTE", HANDOVER, *MOVES):  # each checked by its own code
                if decision.decision == "REROUTE":  # a RETRY along a detour the code offered
                    outcome, errors = await reroute_outcome(
                        decision, failure, history, redis_client
                    )
                elif decision.decision == HANDOVER:  # another robot finishes (handover.py)
                    outcome, errors = await handover_outcome(
                        db, redis_client, decision, tasks, failure, fleet, history
                    )
                else:  # CLEAR_WAY / WAIT: a RETRY with task params
                    outcome, errors = move_outcome(decision, failure, history)
                if outcome is not None:
                    return outcome
                continue
            if decision.decision == Decision.REPLAN or (permanent and decision.decision == "RETRY"):
                if is_compact(tasks):
                    return await replan(decision.reason, permanent)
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
            refused = None if decision.patch.retire_robot_to_maintenance else decision.reason
        except Exception as exc:  # noqa: BLE001 - malformed output or transport failure
            errors = [f"Could not validate supervisory response: {exc}"]
    # the planner sees the places and their ids, the supervisor does not (hard-40 H26: it guessed zone_c_centre)
    if refused and is_compact(tasks):
        return await replan(f"{refused} (patch not valid: {' '.join(errors)})", permanent)
    return {
        "decision": Decision.ESCALATE,
        "decision_reason": "No valid recovery patch: " + " ".join(errors),
        "validation_attempts": 2,
        "validation_errors": errors,
        "supervisory_history": history,
    }
