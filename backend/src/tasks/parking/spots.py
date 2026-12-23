"""Wait spots and who stands where (docs/plans/PLAN.md, group 3). Wait spots come from the map: topo nodes of type
``wait``; one with ``robot`` set is only that robot's, one without is shared. Poses: robot -> (x, y, yaw)."""

from __future__ import annotations

import math

PARK_AFTER_S = 10.0  # idle this long away from every wait spot: leave
PARKED_M = 0.6  # this close to a wait spot: parked
HOLD_M = 1.0  # another robot this close to a drive's goal holds it
SPOT_WAIT_S = 120.0  # a drive waits this long for its goal to be free, then fails
CLEARED_M = (
    1.5  # a robot that held a goal has left it once this far from it (a few cm past HOLD_M is not)
)


def wait_spots(graph, robot: str) -> dict[str, tuple[float, float]]:
    """The wait spots this robot may use: its own and the shared ones."""
    return {
        name: (node["x"], node["y"])
        for name, node in graph.nodes.items()
        if node.get("type") == "wait" and node.get("robot") in (None, robot)
    }


def node_near(graph, node: str, pose, radius: float) -> bool:
    spot = graph.nodes.get(node)
    return spot is not None and math.dist(pose[:2], (spot["x"], spot["y"])) <= radius


def choose_spot(
    graph, robot: str, poses: dict, queued: list[str], taken: set[str], near: bool = False
) -> str | None:
    """Where an idle robot goes: None when it is parked already (``near`` aside); its own spot when no work is
    queued for it and nobody needs its place; else (``near``: another robot waits for where it stands, or a CLEAR_WAY
    names it) the nearest free spot it may use (no other robot on it or driving to it), so clearing a dock is a
    short move (wait_dock), its own if none is free. A robot that is ``near`` leaves the wait spot it stands at
    too: mir1 stood 0.07 m from wait_mir1, on the only lane husky1's detour came back along, so it counted as
    parked and a CLEAR_WAY did nothing (H12 west block, 2026-12-22)."""
    pose, spots = poses.get(robot), wait_spots(graph, robot)
    if pose is None or not spots:
        return None
    here = {name for name, xy in spots.items() if math.dist(pose[:2], xy) <= PARKED_M}
    if here and not near:
        return None
    own = next((name for name in spots if graph.nodes[name].get("robot") == robot), None)
    if not queued and not near and own is not None:
        return own
    free = free_spots(graph, robot, poses, taken | here)
    if free:
        return free[0]
    return None if own in here else own


def free_spots(graph, robot: str, poses: dict, taken: set[str]) -> list[str]:
    """The wait spots ``robot`` may use with no other robot on them or driving to them, nearest first."""
    pose, spots = poses[robot], wait_spots(graph, robot)
    others = [p for r, p in poses.items() if r != robot]
    free = [
        name
        for name, xy in spots.items()
        if name not in taken and all(math.dist(p[:2], xy) > PARKED_M for p in others)
    ]
    return sorted(free, key=lambda name: math.dist(pose[:2], spots[name]))


def holder(poses: dict, robot: str, xy) -> str | None:
    """The other robot nearest to ``xy`` within HOLD_M, if any."""
    near = sorted((math.dist(p[:2], xy), r) for r, p in poses.items() if r != robot)
    return near[0][1] if near and near[0][0] <= HOLD_M else None
