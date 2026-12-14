"""Map Nav2 map-frame paths and graph segments into the same physical space."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import replace

# A cell touched by the travel envelope is exclusive, including in open floor
# where the semantic graph has no edge. Use the larger fleet footprint:
# hypot(0.50 + 0.28, 0.345 + 0.28) = 1.00 m (global padded Husky corners).
CELL_M = 0.5
ENVELOPE_M = 1.0
GOAL_TOLERANCE_M = 0.25  # the configured Navfn tolerance


def _cells(start, end, radius):
    """Conservative segment/cell intersection, including diagonal corner touches."""
    ax, ay = start
    bx, by = end
    dx, dy = bx - ax, by - ay
    # Split sparse segments so a diagonal only visits nearby cells.
    count = max(1, math.ceil(math.hypot(dx, dy) / CELL_M))
    limit = radius + CELL_M / math.sqrt(2)
    for i in range(count):
        x, y = ax + dx * i / count, ay + dy * i / count
        u, v = ax + dx * (i + 1) / count, ay + dy * (i + 1) / count
        for col in range(
            math.floor((min(x, u) - limit) / CELL_M), math.floor((max(x, u) + limit) / CELL_M) + 1
        ):
            for row in range(
                math.floor((min(y, v) - limit) / CELL_M),
                math.floor((max(y, v) + limit) / CELL_M) + 1,
            ):
                cx, cy = (col + 0.5) * CELL_M - x, (row + 0.5) * CELL_M - y
                sx, sy = u - x, v - y
                length2 = sx * sx + sy * sy
                t = min(1, max(0, (cx * sx + cy * sy) / length2)) if length2 else 0
                if math.hypot(cx - t * sx, cy - t * sy) <= limit:
                    yield col, row


def path_cells(
    path: dict, radius: float, goal: tuple[float, float] | None = None
) -> set[tuple[int, int]]:
    """Rasterize every segment of a validated map-frame path."""
    if path["header"]["frame_id"] != "map" or not path["poses"]:
        raise ValueError("Nav2 returned an empty path or a non-map path")
    points = []
    for pose in path["poses"]:
        if pose["header"]["frame_id"] not in ("", "map"):
            raise ValueError("Mixed frames in Nav2 path")
        position = pose["pose"]["position"]
        point = float(position["x"]), float(position["y"])
        if not all(map(math.isfinite, point)):
            raise ValueError("Non-finite position in Nav2 path")
        points.append(point)
    if goal is not None and math.dist(points[-1], goal) > GOAL_TOLERANCE_M:
        raise ValueError("Nav2 path ends outside the destination tolerance")
    return {
        cell for a, b in zip([points[0], *points[:-1]], points) for cell in _cells(a, b, radius)
    }


def reaching(plan, goal: tuple[float, float]):
    """A path stopping short of the goal (S9c: a robot on the dock) is no valid path for now (aborted)."""
    from stores.ros.RosBridgeStore import GoalStatus  # that module imports this one

    poses = (plan.values.get("path") or {}).get("poses") if plan.success else None
    if not poses:
        return plan
    short = math.dist(tuple(float(poses[-1]["pose"]["position"][k]) for k in "xy"), goal)
    if short <= GOAL_TOLERANCE_M:
        return plan
    why = f"the planned path stops {short:.2f} m short of the goal (something on it?)"
    return replace(plan, status=GoalStatus.STATUS_ABORTED, success=False, values={"error": why})


class PathReservations:
    def __init__(self, graph):
        self.edges = defaultdict(set)
        self.junctions = defaultdict(dict)
        for name, node in graph.nodes.items():
            if node.get("type") in {"junction", "home", "dock", "zone", "truck"}:
                cell = math.floor(node["x"] / CELL_M), math.floor(node["y"] / CELL_M)
                self.junctions[cell][name] = int(node.get("capacity", 1))
        for edge in graph.edges:
            a, b = (graph.nodes[edge[k]] for k in ("from", "to"))
            for cell in _cells((a["x"], a["y"]), (b["x"], b["y"]), 0):
                self.edges[cell].add(edge["key"])

    def segments(self, path: dict, goal: tuple[float, float]) -> tuple[list[str], dict[str, int]]:
        """Reserve all traversed edges, junction approaches and open-floor cells."""
        cells = path_cells(path, ENVELOPE_M, goal)
        keys = {f"lock:cell:{x}:{y}" for x, y in cells}
        junctions = {}
        for cell in cells:
            junctions.update(self.junctions.get(cell, {}))
            keys.update(self.edges.get(cell, ()))
        return sorted(keys), junctions
