"""The camera picture of a failed drive in the supervisor's message (tasks/obstacle_picture.py takes it).

Only for a model that reads pictures (``accepts_pictures``: Claude on Bedrock, also behind a wrapper); any other model, a failure without a
picture or a picture gone from Redis give the same text-only message as before. The picture adds facts; the decision
is checked by the same code as without it."""

from __future__ import annotations

import logging

from stores.ros.camera_store import PICTURE_KEY

logger = logging.getLogger(__name__)

PICTURE_NOTE = """The picture is {robot}'s front camera, taken after this drive failed for good: the robot's own \
recovery did not help. Look at what stands in its way: a robot, a box or pallet, a person, a shelf, or nothing.
Start "reason" with "Camera: <what you see>." Then decide with the same decisions and the same rules; the picture \
does not lift a rule. The fleet's robots look like carts or vehicles (a MiR is a flat grey cart that may bear a label): a robot \
values.seen names near this one is that robot, an IDLE one: CLEAR_WAY. Something that moves away by itself (a \
working robot, a person): WAIT. Something that stays \
(a box, a pallet, a fallen load): REROUTE when values.detours offers a way round it, else REPLAN when the \
mission's text offers another way, else ESCALATE. A person in the way: WAIT or ESCALATE, never CLEAR_WAY or \
REROUTE. Racks, boxes on racks and pallets beside free floor are not in the way. With values.front.front_m over 2, \
no values.no_progress and a path found, nothing you see ahead stopped the robot, a pallet further on neither: it is \
too far away, so count it as nothing in the way. Nothing in the way: RETRY, also when values.detours offers ways (a \
REROUTE would close free floor for the whole fleet), except with values.no_progress, values.closed or a reason that \
says no path was found: there an empty picture proves nothing (the robot may face away from what blocks it), so \
follow the rule for those values."""


async def with_picture(messages: list, llm, redis_store, failure: dict) -> list:
    """``messages`` with the picture and PICTURE_NOTE added to the last user message, when there is one to add."""
    camera = (failure.get("values") or {}).get("camera") or {}
    if not camera.get("picture") or not reads_pictures(llm):
        return messages
    data = await load_picture(redis_store, camera["picture"])
    if not data:
        return messages
    role, text = messages[-1]
    picture = {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png", "data": data},
    }
    note = PICTURE_NOTE.format(robot=camera.get("robot") or failure.get("robot_id"))
    return [*messages[:-1], (role, [text, note, picture])]


def reads_pictures(llm) -> bool:
    """The model, or the one a wrapper passes calls on to (``.llm``: benchmarks' MeasuredLLM), reads pictures."""
    for _ in range(5):
        if llm is None or getattr(llm, "accepts_pictures", False):
            return llm is not None
        llm = getattr(llm, "llm", None)
    return False


async def load_picture(redis_store, picture: str) -> str | None:
    client = getattr(redis_store, "redis", None)
    if client is None:
        return None
    try:
        return await client.get(PICTURE_KEY.format(picture))
    except Exception as exc:  # noqa: BLE001 - no picture: the supervisor decides from the text
        logger.warning("Camera picture %s not readable: %r", picture, exc)
        return None
