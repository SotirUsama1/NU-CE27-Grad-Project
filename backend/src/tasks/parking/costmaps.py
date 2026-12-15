"""A robot's costmaps cleared before it plans again. S10c of 2026-12-15: after mir1 left the dock, husky1 found no path
there six times and failed; its first plans after the recovery had cleared its costmaps worked."""

from __future__ import annotations

import logging

from helpers.config import get_settings

logger = logging.getLogger(__name__)

CALL_S = 3.0
SERVICES = (  # warehouse_navigation unstick.py's
    "global_costmap/clear_entirely_global_costmap",
    "local_costmap/clear_entirely_local_costmap",
)


async def clear_costmaps(bridge, robot: str) -> None:
    """Best effort; nothing without a connected rosbridge or with ROBOT_CARGO off (the offline runs)."""
    call = getattr(bridge, "_call_service", None)
    if not get_settings().ROBOT_CARGO or call is None or not getattr(bridge, "connected", False):
        return
    for service in SERVICES:
        try:
            await call(f"/{robot}/{service}", {}, timeout=CALL_S)
        except Exception as exc:  # noqa: BLE001 - the plan is asked for all the same
            logger.warning("%s: %s failed: %r", robot, service, exc)
