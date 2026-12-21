"""The supervisory REPLAN path of the execution node (split out of execution.py)."""

from __future__ import annotations

import logging

from stores.agents.side_effects import hold_robot_for_human
from stores.agents.state import Decision, WorkflowState
from stores.agents.steps import ordered_tasks, plan_steps

logger = logging.getLogger(__name__)


async def replan(
    db, wake_dispatcher, state: WorkflowState, mission_id: str | None, failure: dict
) -> dict:
    """Supervisory REPLAN: rebuild the remaining sequence from the failed task's position, so the claim-gating
    prefix (the preceding COMPLETED task) stays intact; a DAG plan only resolves the failure as a RETRY."""
    intent = state.get("intent")
    if db is not None and mission_id and not intent:
        intent = await db.get_mission_plan(mission_id)
    if db is not None and intent and "steps" in intent and failure.get("event_id"):
        if not await db.resolve_task_failure(failure, Decision.RETRY):
            return {}
        await wake_dispatcher(mission_id)
        return {"status": "PLANNED"}
    if db is None or not intent or not intent.get("destination_node"):
        reason = "replan impossible: no grounded mission plan available"
        logger.warning("Mission %s: %s", mission_id, reason)
        if db is not None and failure.get("event_id"):
            await hold_robot_for_human(db, failure)  # keeps the camera picture
            return {
                "tasks": [],
                "decision": Decision.ESCALATE,
                "status": "ESCALATED",
                "error": reason,
            }
        return {"tasks": [], "status": "REPLAN_FAILED", "error": reason}

    failed = await db.get_task(failure["task_id"]) if failure.get("task_id") else None
    first_order = int(failed["sequence_order"]) if failed else 1
    remaining = ordered_tasks(intent, start=first_order)
    recorded = bool(failure.get("event_id"))
    if not remaining:
        if recorded:
            reason = "replan impossible: failed step is outside the grounded plan"
            await hold_robot_for_human(db, failure)  # keeps the camera picture
            return {
                "tasks": [],
                "decision": Decision.ESCALATE,
                "status": "ESCALATED",
                "error": reason,
            }
        remaining = [
            {**step, "sequence_order": order}
            for order, step in enumerate(plan_steps(intent), start=first_order)
        ]

    rows = []
    if mission_id:
        options = {"failure": failure} if recorded else {}
        if recorded:
            remaining[0]["params"] = {
                **remaining[0]["params"],
                "attempts": failure["attempts"] + 1,
            }
        rows = await db.create_tasks_batch(
            mission_id,
            remaining,
            mission_status="PLANNED",
            delete_from_sequence_order=first_order,
            **options,
        )
    await wake_dispatcher(mission_id)
    logger.info(
        "Mission %s replanned from step %d (%d primitives)", mission_id, first_order, len(rows)
    )
    return {"tasks": rows, "intent": intent, "status": "PLANNED"}
