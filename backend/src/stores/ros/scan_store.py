"""The nearest thing a robot's lidar sees straight ahead (Sim: a 360-ray LaserScan on /<robot>/scan, angle 0 = the
robot's front on husky1, mir1 and jackal1).

For the supervisor of a failed drive: a robot that got no closer while the lidar sees nothing near ahead is blocked by
something the lidar cannot see (H12 2026-12-22: a 0.25 m box under husky1's 0.4 m lidar). Its own short WebSocket,
like camera_store.py; every failure is None, never an exception."""

from __future__ import annotations

import asyncio
import json
import logging
import math

import websockets
from websockets.exceptions import WebSocketException

logger = logging.getLogger(__name__)

TYPE = "sensor_msgs/msg/LaserScan"
AHEAD_DEG = 20.0  # either side of straight ahead
TIMEOUT_S = 5.0


async def front_distance(url: str, robot: str, timeout_s: float = TIMEOUT_S) -> float | None:
    """Metres to the nearest lidar hit within AHEAD_DEG of straight ahead; the scan's range_max when there is none."""
    try:
        scan = await asyncio.wait_for(_next_scan(url, f"/{robot}/scan"), timeout_s)
        return nearest_ahead(scan)
    except TimeoutError:
        logger.warning("%s: no lidar scan within %.1f s", robot, timeout_s)
    except (OSError, WebSocketException, LookupError, TypeError, ValueError) as exc:
        logger.warning("%s: no lidar scan: %r", robot, exc)
    return None


async def _next_scan(url: str, topic: str) -> dict:
    async with websockets.connect(url, close_timeout=0.5) as ws:
        await ws.send(json.dumps({"op": "subscribe", "topic": topic, "type": TYPE}))
        async for raw in ws:
            message = json.loads(raw)
            if message.get("op") == "publish" and message.get("topic") == topic:
                return message["msg"]
    raise ConnectionError("rosbridge closed the connection")


def nearest_ahead(scan: dict) -> float:
    low, high, limit = scan["range_min"], scan["range_max"], math.radians(AHEAD_DEG)
    hits = [
        r
        for i, r in enumerate(scan["ranges"])
        if r is not None
        and low <= r <= high
        and abs(_wrapped(scan["angle_min"] + i * scan["angle_increment"])) <= limit
    ]
    return round(min(hits, default=high), 2)


def _wrapped(angle: float) -> float:
    return math.atan2(math.sin(angle), math.cos(angle))
