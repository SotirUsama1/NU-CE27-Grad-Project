"""Map geometry of a blocked spot (stores/redis/blocked_spots.py, Part C): where it is, its name, and the map
lines it closes."""

from __future__ import annotations

import math

# a robot stops about 0.5 to 1 m before what blocks it: the spot's centre is this far ahead
AHEAD_M = 1.0
RADIUS_M = 1.5  # map lines closer than this to the centre are closed
BEHIND_M = 0.2  # ... unless their closest point is less than this ahead of the robot
ON_PLACE_M = 0.75  # a spot this close to a rack, dock or wait spot is named after it
WAYS = ("aisle", "junction")  # else after the nearest of these


def ahead_of(x: float, y: float, yaw: float, metres: float = AHEAD_M) -> tuple[float, float]:
    return x + metres * math.cos(yaw), y + metres * math.sin(yaw)


def _closest(p, a, b) -> tuple[float, float]:
    """The point of the segment a-b closest to p."""
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    return ax + t * dx, ay + t * dy


def lines_near(topo, x: float, y: float, robot=None, radius: float = RADIUS_M) -> list[str]:
    """The lock keys of the map lines (topo edges) that pass closer than ``radius`` to (x, y). With ``robot`` (x,
    y, yaw) only those ahead of it: the line it stands on behind it stays open, so it can back out for a detour."""
    nodes = topo.ensure_loaded().nodes
    xy = {name: (node["x"], node["y"]) for name, node in nodes.items()}
    keys = []
    for edge in topo.edges:
        cx, cy = _closest((x, y), xy[edge["from"]], xy[edge["to"]])
        if math.hypot(cx - x, cy - y) >= radius:
            continue
        if robot is not None:
            rx, ry, yaw = robot
            if (cx - rx) * math.cos(yaw) + (cy - ry) * math.sin(yaw) < BEHIND_M:
                continue
        keys.append(edge["key"])
    return sorted(keys)


def nearest_name(topo, x: float, y: float) -> str:
    """The nearest aisle point or junction; a rack, dock or wait spot only when the spot is on it (ON_PLACE_M).
    "Blocked places: box_a_024" or "rack_a1_0" would read as that box or rack being blocked."""
    nodes = topo.ensure_loaded().nodes

    def far(name: str) -> float:
        return math.hypot(nodes[name]["x"] - x, nodes[name]["y"] - y)

    landmark = min((n for n, node in nodes.items() if node.get("type") != "box"), key=far)
    if far(landmark) <= ON_PLACE_M:
        return landmark
    return min((n for n, node in nodes.items() if node.get("type") in WAYS), key=far)


def spot_ahead(topo, x: float, y: float, heading: float) -> dict:
    """The spot AHEAD_M ahead of a robot at (x, y) driving towards ``heading``: name, centre and closed lines."""
    cx, cy = ahead_of(x, y, heading)
    lines = lines_near(topo, cx, cy, robot=(x, y, heading))
    return {
        "name": nearest_name(topo, cx, cy),
        "x": round(cx, 2),
        "y": round(cy, 2),
        "lines": lines,
    }
