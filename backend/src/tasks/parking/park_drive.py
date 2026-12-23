"""The drive of an idle robot to a wait spot (tasks/parking/parker.py): through the dispatcher's reservations like a
task's, released while it drives and parked at its end (brake.py); a drive that did not get there is tried again only
after RETRY_S (S10 on dd6b88b: jackal1 asked every second, its route refused each time)."""

from __future__ import annotations

import asyncio
import logging
import time

from tasks.parking.brake import set_park

logger = logging.getLogger(__name__)

RETRY_S = (
    5.0  # after a drive to a wait spot that did not get there (a route in use), before the next try
)


def drive_to_spot(parker, robot: str, spot: str) -> None:
    from tasks.dispatcher import TaskExecution  # the dispatcher imports this module

    d, execution = parker.d, TaskExecution("", robot, None)

    async def drive():
        arrived = False
        try:
            result = await d._navigate_reserved(execution, spot)
            if result.success and not execution.cancel_requested.is_set():
                await d._release_stopped_execution(execution)
                await d.db.update_robot_telemetry(robot, current_node=spot)
                logger.info("%s parked at %s", robot, spot)
                arrived = True
            elif not execution.cancel_requested.is_set():
                logger.info("%s did not reach %s (status %s)", robot, spot, result.status)
        except Exception as exc:  # noqa: BLE001 - a corridor in use or a lost bridge: try again later
            logger.info("%s could not drive to %s: %r", robot, spot, exc)
        finally:
            if execution.stopped:
                await d._release_stopped_execution(execution)
            if parker.drives.get(robot, (None,))[0] is execution:
                parker.drives.pop(robot)
            parker.idle_since[robot] = time.monotonic()
            if not arrived:
                parker.retry_at[robot] = time.monotonic() + RETRY_S
            await set_park(d.rosbridge_client, robot, True)

    logger.info("%s leaves for %s", robot, spot)
    parker.drives[robot] = (execution, asyncio.create_task(drive()), spot)
