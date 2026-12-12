"""A claimed task's failure, as the dispatcher records it for the supervisory step (moved out of the dispatcher,
C7 T015), and the recovery of a stalled drive (C7 US3, plan D7).

Nav2 Humble gives no error code for "Failed to make progress", so every NAVIGATE_TO that fails gets the recovery,
except a canceled one: an abort, an invalidated reserved path and a timeout too (Gazebo C7 T022: husky2 stood by a
rack, the planner found no path from there, the path was invalidated, then the retry planned in vain until its
deadline; that is the keep-out zone the recovery gets a robot out of). It runs on the robot before
the failure is recorded: the pick bridge's ``unstick`` mode clears the costmaps and drives the robot out of the
planner's keep-out zone. The failure's ``values["recovery"]`` says whether it ran and what it did; the
supervisory step, which sees ``values``, still decides RETRY or ESCALATE.
"""

from __future__ import annotations

import asyncio
import logging
import time

from helpers.config import get_settings
from stores.ros.RosBridgeStore import GoalStatus

logger = logging.getLogger(__name__)


def failure_from_result(result, task: dict) -> dict | None:
    """The failure of a primitive's NavigationResult; None when it succeeded or there was nothing to run."""
    if result is None or result.success:
        return None
    reason = "Navigation timed out" if result.timed_out else "Navigation failed"
    if result.action in ("inspect_zone", "pick"):  # their reason says what failed
        reason = result.values["reason"]
    return {
        "status": result.status if result.status is not None else GoalStatus.STATUS_UNKNOWN,
        "timed_out": result.timed_out,
        "goal_id": result.goal_id,
        "node_id": task.get("target_node"),
        "values": result.values,
        "reason": reason,
    }


def stalled(task: dict, result) -> bool:
    return (
        task.get("primitive_type") == "NAVIGATE_TO"
        and result.action not in ("inspect_zone", "pick")
        and result.status != GoalStatus.STATUS_CANCELED
    )


async def recover_stalled_drive(picker, robot_id: str, task: dict, result, failure: dict) -> None:
    """Adds ``values["recovery"]`` to the failure of a stalled drive: {ran, success, status, detail, seconds}."""
    settings = get_settings()
    if not settings.NAV_STALL_RECOVERY or not stalled(task, result):
        return
    values = failure["values"] = dict(failure.get("values") or {})
    if picker is None:
        values["recovery"] = {"ran": False, "detail": "no pick bridge (ROBOT_CARGO off)"}
        return
    started = time.monotonic()
    try:
        out = await asyncio.wait_for(
            picker.run(robot_id, "", "unstick"), settings.NAV_STALL_RECOVERY_TIMEOUT_S
        )
    except TimeoutError:  # PickStore.run turns its own socket errors into status ERROR
        out = {"status": "ERROR", "error": "no answer in time"}
    values["recovery"] = {
        "ran": True,
        "success": out.get("status") == "RECOVERED",
        "status": out.get("status"),
        "detail": out.get("error") or "",
        "seconds": round(time.monotonic() - started, 1),
    }
    logger.warning(
        "Stalled drive of %s to %s: recovery %s",
        robot_id,
        task.get("target_node"),
        values["recovery"],
    )
