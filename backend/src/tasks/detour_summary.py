"""What the supervisor reads of a detour offer (tasks/detour_offer.py): the spot ahead, and each way without its
via points and path, with the robots near it; and the fleet robot standing on the spot, if one does."""

from __future__ import annotations

import math

NEAR_M = 2.0  # a robot this close to a detour's path is named with it
ON_SPOT_M = (
    1.0  # a robot this close to the spot ahead is what blocks (west run 5: mir1 0.6 m from it)
)


def other_robots(poses: dict, robot: str, seen: list[dict]) -> list[dict]:
    """Every other robot's live position, not only values.seen's (west run 5: mir1 parked by way A, far from husky1
    and its goal, so not in values.seen), with its status where values.seen has it."""
    status = {r["id"]: r.get("status") for r in seen}
    return [
        {"id": r, "at": [p[0], p[1]], "status": status.get(r)}
        for r, p in poses.items()
        if r != robot
    ]


def robot_on_spot(robots: list[dict], spot: dict | None) -> dict | None:
    """The robot standing on the spot ahead: no way round helps, it is to be cleared or waited for."""
    if spot is None:
        return None
    return next((r for r in robots if math.dist(r["at"], (spot["x"], spot["y"])) < ON_SPOT_M), None)


def summary(found: dict, offer: str, robots: list[dict]) -> dict:
    spot = found.get("spot")
    ways = [
        {
            **{k: way[k] for k in ("label", "length_m", "extra_m", "passes", "zones")},
            "robots_near": [_name(r) for r in robots if _near(r, way["path"])],
        }
        for way in found["ways"]
    ]
    out = {"offer": offer, "direct_m": found.get("direct_m"), "ways": ways}
    if spot is not None:
        out["spot"] = {"near": spot["name"], "at": [spot["x"], spot["y"]]}
        if spot.get("robot"):
            out["spot"]["robot"] = spot["robot"]
    if found.get("why"):
        out["none_because"] = found["why"]
    return out


def _name(robot: dict) -> str:
    return f"{robot['id']} {robot['status']}" if robot.get("status") else robot["id"]


def _near(robot: dict, path: list[list[float]]) -> bool:
    return any(math.dist(robot["at"], point) < NEAR_M for point in path)
