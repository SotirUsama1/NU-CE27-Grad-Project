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

# A failure whose reason says the place does not exist can never pass as it is (S9b 2026-12-14: "no place
# called 'shelf_box_a_007'", retried twice): values["permanent"], so the supervisory step does not retry it.
PERMANENT = ("no place called",)
MOVED_M = 0.05  # less than this is no move


def failure_from_result(result, task: dict) -> dict | None:
    """The failure of a primitive's NavigationResult; None when it succeeded or there was nothing to run."""
    if result is None or result.success:
        return None
    reason = "Navigation timed out" if result.timed_out else "Navigation failed"
    values = result.values
    if "/compute_path_" in result.action and result.aborted:  # to_pose, or through_poses (a detour)
        reason = f"Navigation failed: Nav2 found no path to {task.get('target_node')}"
    if values.get("closed") or values.get("no_progress"):  # route_losses.py, drive_progress.py
        reason = values["reason"]
    if result.action in ("inspect_zone", "pick"):  # their reason says what failed
        reason = values["reason"]
        if any(sign in str(reason).lower() for sign in PERMANENT):
            values = {**values, "permanent": True}
    return {
        "status": result.status if result.status is not None else GoalStatus.STATUS_UNKNOWN,
        "timed_out": result.timed_out,
        "goal_id": result.goal_id,
        "node_id": task.get("target_node"),
        "values": values,
        "reason": reason,
    }


def stalled(task: dict, result) -> bool:
    return (
        task.get("primitive_type") == "NAVIGATE_TO"
        and result.action not in ("inspect_zone", "pick")
        and result.status != GoalStatus.STATUS_CANCELED
    )


async def recover_stalled_drive(picker, robot_id: str, task: dict, result, failure: dict) -> None:
    """Adds ``values["recovery"]`` to the failure of a stalled drive: {ran, success, status, moved_m, escaped,
    detail, seconds}. success: it left the keep-out zone; a step away from an obstacle or a costmap
    clear alone is none (``detail`` says so, and the camera takes its picture)."""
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
    moved, escaped = out.get("moved_m") or 0.0, out.get("escaped")
    detail = out.get("error") or ""
    if out.get("status") == "RECOVERED" and escaped is not True:
        detail = "only the costmaps were cleared; the robot did not move"
        if moved >= MOVED_M:
            detail = f"it moved {moved} m away from something close, which may still be in the way"
    values["recovery"] = {
        "ran": True,
        "success": out.get("status") == "RECOVERED" and escaped is True,
        "status": out.get("status"),
        "moved_m": moved,
        "escaped": escaped,
        "detail": detail,
        "seconds": round(time.monotonic() - started, 1),
    }
    logger.warning(
        "Stalled drive of %s to %s: recovery %s",
        robot_id,
        task.get("target_node"),
        values["recovery"],
    )
