"""The detour each running drive follows (Part C): set by drive_progress.watched_drive from a REROUTE's task
params.detour or by path_request (round a saved blocked spot), read by path_request and drive_watch. And each
robot's last Nav2 path: Nav2 drives through gaps the topo map has no line for, so the way a stuck robot was going
comes from it (detour_offer.py)."""

from __future__ import annotations

import math

_detours: dict[int, dict] = {}  # id(TaskExecution) -> the detour of its drive
_paths: dict[str, list[tuple[float, float]]] = {}  # robot -> the points of its last planned path
AHEAD_M = 1.5  # the heading: towards the path point this far beyond the one nearest the robot


def set_detour(execution, detour: dict | None) -> None:
    """Only for the robot it was planned for: a retried task can be claimed by another robot, elsewhere."""
    if detour and detour.get("robot") in (None, execution.robot_id):
        _detours[id(execution)] = detour


def detour_of(execution) -> dict | None:
    return _detours.get(id(execution))


def clear_detour(execution) -> None:
    _detours.pop(id(execution), None)


def remember_path(robot: str, path: dict) -> None:
    _paths[robot] = [
        (p["pose"]["position"]["x"], p["pose"]["position"]["y"]) for p in path.get("poses", [])
    ]


def path_of(robot: str) -> list[tuple[float, float]]:
    """The points of ``robot``'s last planned path (tasks/parking/clear_spot.py keeps off it)."""
    return list(_paths.get(robot) or [])


def path_heading(robot: str, x: float, y: float) -> float | None:
    """Which way ``robot`` at (x, y) was going along its last path; None without one, or at its end."""
    points = _paths.get(robot) or []
    if not points:
        return None
    near = min(range(len(points)), key=lambda i: math.dist(points[i], (x, y)))
    for px, py in points[near:]:
        if math.dist((px, py), (x, y)) >= AHEAD_M:
            return math.atan2(py - y, px - x)
    return None
