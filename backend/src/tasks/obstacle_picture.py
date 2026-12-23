"""A front-camera picture of what stops a robot, for the supervisor (Sim front_camera.urdf.xacro).

Taken only when the drive failed for good: the robot's own recovery is over and did not help. That is a failed
drive whose unstick did not get the robot out, or whose goal something stands on (route_losses ``closed``), or
that got no closer (drive_progress.py), or a step that already failed before. The picture goes to Redis under its own id, not into the failure: the failure is
stored with its task and its tasks go to the LLM as text, so 0.2 MB there would cost every later call. The failure
gets ``values.camera``: {picture (the id) or null, file, robot, detail}. The file (CAMERA_PICTURE_DIR, named by time,
mission, robot and step) is for a human: an escalated task keeps ``params.camera`` (side_effects.py)."""

from __future__ import annotations

import asyncio
import base64
import logging
import time
from pathlib import Path
from uuid import uuid4

from helpers.config import get_settings
from stores.ros.camera_store import PICTURE_KEY, take_picture
from tasks.detour_offer import add_detours
from tasks.drive_failure import failure_from_result, recover_stalled_drive, stalled
from tasks.front_scan import add_front
from tasks.handover_offer import add_handover
from tasks.parking import add_seen

logger = logging.getLogger(__name__)


async def failed_drive(dispatcher, robot: str, task: dict, result, cancel) -> dict | None:
    """The failure of a task's NavigationResult with what the supervisor gets; None when it succeeded."""
    failure = failure_from_result(result, task)
    if failure is not None and not cancel.is_set():
        await after_failed_drive(dispatcher, robot, task, result, failure)
    return failure


async def after_failed_drive(dispatcher, robot: str, task: dict, result, failure: dict) -> None:
    """What the supervisor gets with a failure, in this order: values.recovery (the unstick, drive_failure.py), then
    values.camera (here: it needs the recovery's outcome), values.seen (parking/situation.py), values.front, values.detours, values.handover."""
    await recover_stalled_drive(dispatcher.picker, robot, task, result, failure)
    await add_picture(dispatcher, robot, task, result, failure)
    await add_seen(dispatcher, robot, task, failure)
    await add_front(dispatcher, robot, task, failure)  # values.front: the lidar ahead
    await add_detours(dispatcher, robot, task, failure)  # values.detours (after values.seen)
    await add_handover(dispatcher, robot, task, failure)  # values.handover (Part D)


def last_resort(task: dict, result, failure: dict) -> bool:
    if not stalled(task, result):
        return False
    values = failure.get("values") or {}
    recovered = (values.get("recovery") or {}).get("success") is True
    retried = int((task.get("params") or {}).get("attempts") or 0) >= 1
    ended = values.get("closed") or values.get("no_progress")
    return not recovered or bool(ended) or retried


async def add_picture(dispatcher, robot: str, task: dict, result, failure: dict) -> None:
    """Adds ``values.camera`` to a failure that is a last resort; never raises."""
    settings = get_settings()
    if not settings.CAMERA_PICTURES or not last_resort(task, result, failure):
        return
    values = failure["values"] = dict(failure.get("values") or {})
    bridge, store = dispatcher.rosbridge_client, dispatcher.redis
    url = getattr(bridge, "url", None) or settings.ROSBRIDGE_WS_URL
    started = time.monotonic()
    png = await take_picture(url, robot, settings.CAMERA_PICTURE_TIMEOUT_S)
    waited = round(time.monotonic() - started, 2)
    camera = {"picture": None, "file": None, "robot": robot, "seconds": waited}
    camera["detail"] = "no picture from the camera"
    if png is not None:
        picture = uuid4().hex
        camera["file"] = await asyncio.to_thread(save_file, png, robot, task, picture)
        try:
            encoded = base64.b64encode(png).decode()
            await store.redis.set(
                PICTURE_KEY.format(picture), encoded, ex=settings.CAMERA_PICTURE_TTL_S
            )
            camera.update(picture=picture, detail=f"{len(png) // 1024} KB PNG")
        except Exception as exc:  # noqa: BLE001 - no Redis: the supervisor decides without the picture
            camera["detail"] = f"picture not stored: {exc!r}"
    values["camera"] = camera
    logger.warning(
        "Drive of %s to %s failed for good: camera %s", robot, task.get("target_node"), camera
    )


def save_file(png: bytes, robot: str, task: dict, picture: str) -> str | None:
    """The picture as <time>_<mission>_<robot>_<step>.png in CAMERA_PICTURE_DIR; its absolute path, None on failure."""
    mission, step = str(task.get("mission_id") or "-")[:8], task.get("step_key") or "step"
    name = f"{time.strftime('%Y%m%d-%H%M%S')}_{mission}_{robot}_{step}_{picture[:6]}.png"
    try:
        folder = Path(get_settings().CAMERA_PICTURE_DIR).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(png)
        return str(folder / name)
    except OSError as exc:
        logger.warning("Camera picture not saved in %s: %r", get_settings().CAMERA_PICTURE_DIR, exc)
        return None
