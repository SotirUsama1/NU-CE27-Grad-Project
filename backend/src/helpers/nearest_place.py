"""Where a robot is right now, in the map's words: the nearest place of the topo graph to its live x, y (Part B).
current_node is only the last place the robot arrived at; a robot on its way is between places."""

from __future__ import annotations

import json
import math
from functools import cache
from pathlib import Path

from helpers.config import get_settings

BACKEND = Path(__file__).resolve().parents[2]


@cache
def _places(path: str) -> tuple[tuple[str, float, float, str | None], ...]:
    file = Path(path)
    if not file.is_absolute() and not file.exists():
        # as helpers.fleet: the working directory first, else the source tree's backend/
        file = BACKEND / file
    nodes = json.loads(file.read_text())["nodes"]
    return tuple((name, node["x"], node["y"], node.get("zone")) for name, node in nodes.items())


def nearest_place(x: float | None, y: float | None) -> dict | None:
    """{"near", "zone", "off_m"}: the closest place and how far the robot is from it; None without a position."""
    if x is None or y is None:
        return None
    name, px, py, zone = min(
        _places(get_settings().TOPO_MAP_PATH), key=lambda p: (p[1] - x) ** 2 + (p[2] - y) ** 2
    )
    return {"near": name, "zone": zone, "off_m": round(math.hypot(px - x, py - y), 1)}


def live_position(robot: dict) -> dict:
    """What the planner and the supervisor get about where a robot is now: x, y, the nearest place and how far
    from it; nothing while the robot has sent no position (the prompt then says only current_node, as before)."""
    x, y = robot.get("x"), robot.get("y")
    place = nearest_place(x, y)
    if place is None:
        return {}
    return {"x": round(x, 1), "y": round(y, 1), "near": place["near"], "near_off_m": place["off_m"]}
