"""Ends a task drive that gets no closer to its goal, so the supervisor decides instead of the 600 s deadline.

Nav2 aborts only when the robot stops moving; a robot that turns, backs up or plans route after route away from
the goal goes on until the deadline. Measured on the Gazebo runs of 2026-12-14..20: a normal drive got no 1 m
closer for at most ~100 s (H17: husky1 turned on the spot at home for 95 s, then drove), real trouble 80..240 s,
H01's deadlock 3.5 h. So: no NAV_NO_PROGRESS_M closer in NAV_NO_PROGRESS_S of driving ends the drive; the robot's
traffic guard (STOP / YIELD) pauses that clock but counts as waiting, and more than NAV_WAIT_LIMIT_S of waiting
ends it too. The clock starts when the drive has its route, not during a wait for its goal (tasks/parking).
The clock and the distance along the map: drive_watch.py, drive_distance.py.

The drive ends through its own stop signal; a real cancel still reaches the task. Its result becomes an ABORTED
failure with ``values.no_progress`` and a reason (unstick, picture, supervisor follow). A drive out of time
stays a timeout and is escalated as before (test_stress_failures: the watchdog's stop and release)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace

from helpers.config import get_settings
from stores.ros.RosBridgeStore import GoalStatus
from tasks.detour_registry import clear_detour, set_detour
from tasks.drive_watch import watch_progress

logger = logging.getLogger(__name__)


class DriveStop(asyncio.Event):
    """Stands in for a drive's cancel event: set() from outside is a real cancel and goes on to it; stall() only
    stops the drive."""

    def __init__(self, real: asyncio.Event) -> None:
        super().__init__()
        self.real = real

    def set(self) -> None:
        self.real.set()
        super().set()

    def stall(self) -> None:
        super().set()


async def watched_drive(dispatcher, execution, task: dict):
    """``dispatcher._navigate_reserved`` to the task's target with the no-progress check, along the task's detour
    if a REROUTE gave it one (path_request.py); its result, or the no-progress failure."""
    settings, real, target = get_settings(), execution.cancel_requested, task["target_node"]
    set_detour(execution, (task.get("params") or {}).get("detour"))
    try:
        if settings.NAV_NO_PROGRESS_S <= 0 or dispatcher.rosbridge_client is None:
            return await dispatcher._navigate_reserved(execution, target)
        return await _watched(dispatcher, execution, target, settings, real)
    finally:
        clear_detour(execution)


async def _watched(dispatcher, execution, target: str, settings, real):
    stop = execution.cancel_requested = DriveStop(real)
    report: dict = {}
    watch = asyncio.create_task(watch_progress(dispatcher, execution, target, stop, report))
    forward = asyncio.create_task(_forward(real, stop))
    try:
        result = await dispatcher._navigate_reserved(execution, target)
    finally:
        execution.cancel_requested = real
        for helper in (watch, forward):
            helper.cancel()
        await asyncio.gather(watch, forward, return_exceptions=True)
    if not report or real.is_set():
        return result
    logger.warning(report["reason"])
    values = {**result.values, "no_progress": report, "reason": report["reason"]}
    values.pop("invalid_path", None)
    return replace(
        result, status=GoalStatus.STATUS_ABORTED, success=False, timed_out=False, values=values
    )


async def _forward(real: asyncio.Event, stop: DriveStop) -> None:
    await real.wait()
    stop.stall()
