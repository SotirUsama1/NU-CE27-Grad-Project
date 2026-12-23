"""Ways round a blocked spot (Part C): the code finds up to 3 real detours on the map, the supervisor picks one.

Nav2 plans on what its lidar sees now and forgets an obstacle once the robot turns away, so it drives back into
the same blocked aisle. A detour here avoids the map lines the spot ahead of the robot closes, and every saved
spot's lines (stores/redis/blocked_spots.py). Detour B and C make the lines of the earlier ones PENALTY times dearer
so they are other ways, not the same one again; one that mostly repeats an earlier one, or is much longer than the
direct way, is dropped. Nav2 still drives each detour, through its via points (VIA_EVERY_M apart).
"""

from __future__ import annotations

import heapq
import math

from stores.topo.spot_lines import BEHIND_M

PENALTY = 4.0
SAME_SHARE = 0.7  # a detour sharing this much of its length with an earlier one is the same way
# a detour longer than max(LONGER x direct, direct + LONGER_M) is dropped
LONGER, LONGER_M = 2.5, 30.0
VIA_EVERY_M = 3.0
HEADING_M = 1.0  # the robot's heading: towards the first point of its direct route this far away
LABELS = "ABC"


def shortest(topo, start: str, goal: str, closed: set[str], dearer: dict | None = None):
    """(length in metres, [edge records]) of the cheapest way avoiding ``closed``; None when there is none."""
    best, back, todo = {start: 0.0}, {}, [(0.0, start)]
    while todo:
        cost, node = heapq.heappop(todo)
        if node == goal:
            break
        if cost > best[node]:
            continue
        for edge in topo.neighbors(node):
            if edge["key"] in closed:
                continue
            step = cost + edge["weight"] * (dearer or {}).get(edge["key"], 1.0)
            if step < best.get(edge["to"], math.inf):
                best[edge["to"]], back[edge["to"]] = step, edge
                heapq.heappush(todo, (step, edge["to"]))
    if goal not in best:
        return None
    edges, node = [], goal
    while node != start:
        edges.append(back[node])
        node = back[node]["from"]
    edges.reverse()
    return sum(edge["weight"] for edge in edges), edges


def start_node(topo, x: float, y: float, heading: float | None = None) -> str:
    """The nearest place that is not a box and, with ``heading``, not ahead of the robot (that is where it is
    blocked): the detour starts from there."""
    nodes = topo.ensure_loaded().nodes

    def ok(node: dict) -> bool:
        ahead = (node["x"] - x) * math.cos(heading or 0) + (node["y"] - y) * math.sin(heading or 0)
        return node.get("type") != "box" and (heading is None or ahead < BEHIND_M)

    return min((n for n, v in nodes.items() if ok(v)), key=lambda n: _far(nodes[n], x, y))


def _far(node: dict, x: float, y: float) -> float:
    return math.hypot(node["x"] - x, node["y"] - y)


def route_heading(topo, x: float, y: float, edges: list[dict], goal: str) -> float | None:
    """Towards the first point of the route at least HEADING_M from the robot, else the goal; None when the goal
    is closer than that."""
    nodes = topo.nodes
    for name in [edge["to"] for edge in edges] + [goal]:
        if _far(nodes[name], x, y) >= HEADING_M:
            return math.atan2(nodes[name]["y"] - y, nodes[name]["x"] - x)
    return None


def via_points(topo, x: float, y: float, edges: list[dict]) -> list[list[float]]:
    """Places along the detour, VIA_EVERY_M apart and as far from the goal, for Nav2's path through poses; boxes
    left out. One nearer the goal makes a corner right before it (H12 2026-12-23: husky1 slid past the dock)."""
    nodes, via, last = topo.nodes, [], (x, y)
    goal = nodes[edges[-1]["to"]]
    for edge in edges[:-1]:
        node = nodes[edge["to"]]
        apart = min(math.dist(last, (node["x"], node["y"])), _far(node, goal["x"], goal["y"]))
        if node.get("type") != "box" and apart >= VIA_EVERY_M:
            via.append([round(node["x"], 2), round(node["y"], 2)])
            last = (node["x"], node["y"])
    return via
