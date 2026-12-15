"""Peter's park brake (warehouse_gripper parking_brake plugin, service /<robot>/park) around the backend's drives, as
his navigator.py does around a trip: released before a drive, parked when the robot stands (after a drive, and once
while it waits idle). Parked, a robot is held while no drive command comes: it stops the MiR circling by itself, but a
robot parked while it drives freezes whenever Nav2 pauses its commands (6 of 6 open-floor drives with the brake off,
2 of 6 while it was parked every 5 s, 2026-12-15), so a drive always runs released."""

from __future__ import annotations

import logging
import time

from helpers.config import get_settings

logger = logging.getLogger(__name__)

CALL_S = 3.0  # s for one service call
RELEASE_TRIES = 3  # a drive must not start parked: a slow release is asked again
ASK_AGAIN_S = 10.0  # after a failed park, before the robot is asked to park again (parker.py)
failed_at: dict[str, float] = {}  # robot -> its last failed park


async def set_park(bridge, robot: str, on: bool) -> bool:
    """Park brake on or off; True when the robot confirmed it. A failure is never remembered for a release: one
    slow answer must not leave a robot parked for the rest of the run. False without a connected rosbridge or with
    ROBOT_CARGO off (no real arms: the offline runs)."""
    call = getattr(bridge, "_call_service", None)
    if not get_settings().ROBOT_CARGO or call is None or not getattr(bridge, "connected", False):
        return False
    if on and time.monotonic() - failed_at.get(robot, float("-inf")) < ASK_AGAIN_S:
        return False
    error: object = None
    for _ in range(1 if on else RELEASE_TRIES):
        try:
            answer = await call(f"/{robot}/park", {"data": on}, timeout=CALL_S)
            if answer.get("success", True):
                failed_at.pop(robot, None)
                return True
            error = answer.get("message")
        except RuntimeError as exc:  # rosbridge refused: no such service (a robot with no arm)
            error = exc
            break
        except Exception as exc:  # noqa: BLE001 - slow or disconnected: a drive goes on without the brake
            error = repr(exc)
    if on:
        failed_at[robot] = time.monotonic()
    logger.warning("%s: park brake not %s (%s)", robot, "on" if on else "released", error)
    return False
