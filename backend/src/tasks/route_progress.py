"""How far along its route a robot is, and which part behind it stays reserved (tasks/route_drive.py)."""

from __future__ import annotations

import math

KEEP_BEHIND_M = 2.0  # of the route behind the robot stays reserved: it may back up and turn
OFF_ROUTE_M = 1.0  # further from the route than this, nothing is freed


def points_of(path: dict) -> list[tuple[float, float]]:
    places = [pose["pose"]["position"] for pose in path.get("poses") or []]
    return [(float(p["x"]), float(p["y"])) for p in places]


def progress(points: list, at: int, pose) -> int:
    """The index of the route point the robot is at: never back, and not across to a later pass of a route that
    comes back near itself (it looks KEEP_BEHIND_M ahead)."""
    best, best_off, ahead = at, OFF_ROUTE_M, 0.0
    for i in range(at, len(points)):
        ahead += math.dist(points[i], points[i - 1]) if i > at else 0.0
        if ahead > KEEP_BEHIND_M:
            break
        if (off := math.dist(points[i], pose[:2])) <= best_off:
            best, best_off = i, off
    return best


def kept_from(points: list, at: int) -> int:
    """The first route point that stays reserved: KEEP_BEHIND_M before ``at``."""
    behind = 0.0
    while at > 0 and behind < KEEP_BEHIND_M:
        behind += math.dist(points[at], points[at - 1])
        at -= 1
    return at
