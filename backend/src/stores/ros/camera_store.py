"""One picture from a robot's front camera (Sim front_camera.urdf.xacro), as PNG bytes.

Its own short WebSocket, apart from RosBridgeStore's: a frame is about 0.7 MB of JSON, and poses and heartbeats must
not wait behind it. A picture only helps the supervisor, so every failure here is None, never an exception."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import struct
import zlib

import websockets
from websockets.exceptions import WebSocketException

logger = logging.getLogger(__name__)

TYPE = "sensor_msgs/msg/Image"
PICTURE_KEY = "camera:picture:{}"  # Redis: a picture of a failed drive, base64 PNG (tasks/obstacle_picture.py)
TIMEOUT_S = 3.0  # connecting, waiting for a frame and receiving it, together
MAX_FRAME_BYTES = 8 * 1024 * 1024


async def take_picture(url: str, robot: str, timeout_s: float = TIMEOUT_S) -> bytes | None:
    """The next frame of /<robot>/camera/image_raw as PNG; None when there is none in time."""
    seen: dict = {}  # what rosbridge sent: op -> count, and the stage reached (for a picture that never came)
    try:
        message = await asyncio.wait_for(
            _next_frame(url, f"/{robot}/camera/image_raw", seen), timeout_s
        )
        return await asyncio.to_thread(to_png, message)
    except TimeoutError:
        logger.warning("%s: no camera picture within %.1f s (%s)", robot, timeout_s, seen)
    except (OSError, WebSocketException, LookupError, TypeError, ValueError, AttributeError) as exc:
        logger.warning("%s: no camera picture: %r", robot, exc)
    return None


async def _next_frame(url: str, topic: str, seen: dict) -> dict:
    seen["stage"] = "connecting"
    async with websockets.connect(url, max_size=MAX_FRAME_BYTES, close_timeout=0.5) as ws:
        await ws.send(json.dumps({"op": "subscribe", "topic": topic, "type": TYPE}))
        seen["stage"] = "subscribed"
        parts: dict = {}  # fragment id -> {num: data}
        async for raw in ws:
            message = _joined(json.loads(raw), parts, seen)
            if (
                message is not None
                and message.get("op") == "publish"
                and message.get("topic") == topic
            ):
                return message["msg"]
    raise ConnectionError("rosbridge closed the connection")


def _joined(message: dict, parts: dict, seen: dict) -> dict | None:
    """rosbridge cuts a message over its max_message_size (1 MB) into fragments: the whole one when the last came.
    H12 2026-12-22: every frame came in fragments during the runs, and the pictures were lost."""
    op = message.get("op")
    seen[op] = seen.get(op, 0) + 1
    if op != "fragment":
        return message
    got = parts.setdefault(message["id"], {})
    got[message["num"]] = message["data"]
    seen["total"] = message["total"]
    if len(got) < message["total"]:
        return None
    del parts[message["id"]]
    return json.loads("".join(got[n] for n in range(message["total"])))


def to_png(image: dict) -> bytes:
    """A sensor_msgs/Image (rgb8, data as rosbridge sends it) as PNG, with the standard library only."""
    if image["encoding"] != "rgb8":
        raise ValueError(f"camera encoding {image['encoding']!r}, expected rgb8")
    width, height, step = image["width"], image["height"], image["step"]
    raw = image[
        "data"
    ]  # base64, or a list of numbers (a run's frames came about 3 times bigger, in fragments)
    data = bytes(raw) if isinstance(raw, list) else base64.b64decode(raw, validate=True)
    if width <= 0 or height <= 0 or step < width * 3 or len(data) != step * height:
        raise ValueError(f"camera frame {width}x{height}, step {step}, has {len(data)} bytes")
    # every PNG row starts with its filter type, 0 = none
    rows = b"".join(b"\0" + data[y * step : y * step + width * 3] for y in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8 bits a colour, RGB
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(rows))
        + _chunk(b"IEND", b"")
    )


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
