"""What a supervisory decision does to the robot, mission and task: hold for a human, clean up a cancel, re-queue
a retry (split out of supervisory.py)."""

from __future__ import annotations

import logging

from stores.agents.state import Decision, WorkflowState

logger = logging.getLogger(__name__)


async def hold_robot_for_human(db, failure: dict) -> None:
    """ESCALATE side effects: robot to MAINTENANCE, mission to ESCALATED."""
    if failure.get("event_id"):
        camera = (failure.get("values") or {}).get(
            "camera"
        )  # the obstacle's picture, for the human
        await db.resolve_task_failure(
            failure, Decision.ESCALATE, {"camera": camera} if camera else None
        )
        return
    robot_id = failure.get("robot_id")
    mission_id = failure.get("mission_id")
    try:
        if robot_id:
            await db.set_robot_status(robot_id, "MAINTENANCE")
        if mission_id:
            await db.update_mission_status(mission_id, "ESCALATED")
    except Exception:  # pragma: no cover - escalation must never crash triage
        logger.exception("Escalation side effects failed for %s", robot_id)


async def cleanup_canceled_goal(db, failure: dict) -> None:
    """Handle STATUS_CANCELED: reset robot to IDLE (never MAINTENANCE) and cancel mission/task."""
    robot_id = failure.get("robot_id")
    mission_id = failure.get("mission_id")
    task_id = failure.get("task_id")
    try:
        if robot_id:
            await db.set_robot_status(robot_id, "IDLE")
        if task_id and hasattr(db, "update_task_status"):
            await db.update_task_status(task_id, "CANCELED")
        if mission_id and hasattr(db, "update_mission_status"):
            await db.update_mission_status(mission_id, "CANCELED")
    except Exception:  # pragma: no cover - cleanup must never crash triage
        logger.exception("Cancellation cleanup failed for %s", robot_id)


def make_retry_node(db=None):
    """Build the ``retry`` node: re-queue a FAILED task unchanged."""

    async def retry_node(state: WorkflowState) -> dict:
        failure = dict(state.get("failure_context") or {})
        task_id = failure.get("task_id")
        mission_id = failure.get("mission_id")
        if db is not None and failure.get("event_id"):
            extra = state.get("retry_params")  # CLEAR_WAY / WAIT (clear_way.py)
            await db.resolve_task_failure(failure, Decision.RETRY, *([extra] if extra else []))
            return {"status": "RETRYING"}
        if db is not None and task_id:
            task = await db.get_task(task_id)
            if task is not None and task.get("status") == "FAILED":
                attempts = await db.increment_task_attempts(task_id)
                # PENDING with the robot pin cleared: claimable again by any
                # robot that completed the preceding primitive.
                await db.unclaim_task(task_id)
                if mission_id:
                    await db.update_mission_status(mission_id, "PLANNED")
                logger.info("Task %s re-queued for retry (attempt %d)", task_id, attempts)
            else:
                logger.debug("Task %s not in FAILED state; nothing to re-queue", task_id)
        return {"status": "RETRYING"}

    return retry_node
