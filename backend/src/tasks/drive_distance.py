"""How far a robot still is from its goal along the map's routes (for drive_progress.py), not in a straight line:
a robot driving round a rack gets further from the goal in a straight line while it makes progress."""

from __future__ import annotations

import heapq
import itertools
import math

NEAR_M = 2.5  # map edges this close to the robot are where it may join the map


class GoalDistance:
    def __init__(self, topo, target: str) -> None:
        nodes = topo.nodes
        self.goal = (float(nodes[target]["x"]), float(nodes[target]["y"]))
        self.points = {n: (float(v["x"]), float(v["y"])) for n, v in nodes.items()}
        near: dict[str, list[tuple[str, float]]] = {}
        self.edges = []
        for edge in topo.edges:
            a, b = edge["from"], edge["to"]
            if a in self.points and b in self.points:
                length = math.dist(self.points[a], self.points[b])
                near.setdefault(a, []).append((b, length))
                near.setdefault(b, []).append((a, length))
                self.edges.append((a, b))
        self.along = {target: 0.0}  # each map point -> metres to the goal along the map
        todo = [(0.0, target)]
        while todo:
            metres, node = heapq.heappop(todo)
            if metres > self.along[node]:
                continue
            for other, length in near.get(node, []):
                if metres + length < self.along.get(other, math.inf):
                    self.along[other] = metres + length
                    heapq.heappush(todo, (metres + length, other))

    def left(self, xy) -> float:
        """Metres to the goal: to the nearest map edge, then along it and the map; straight when none is near."""
        straight = math.dist(xy, self.goal)
        best = straight if straight <= NEAR_M else math.inf
        for a, b in self.edges:
            (ax, ay), (bx, by) = self.points[a], self.points[b]
            dx, dy = bx - ax, by - ay
            share = ((xy[0] - ax) * dx + (xy[1] - ay) * dy) / ((dx * dx + dy * dy) or 1.0)
            on = (ax + dx * min(1.0, max(0.0, share)), ay + dy * min(1.0, max(0.0, share)))
            if (off := math.dist(xy, on)) > NEAR_M:
                continue
            for end in (a, b):
                if end in self.along:
                    best = min(best, off + math.dist(on, self.points[end]) + self.along[end])
        return best if best < math.inf else straight


class ViaDistance:
    """Metres to the goal along a detour (Part C): to the next via point, then from point to point. A via point
    counts as passed this close (Nav2's path goes through each)."""

    PASSED_M = 1.5

    def __init__(self, via, goal) -> None:
        self.points = [tuple(point) for point in via] + [tuple(goal)]
        self.next = 0

    def left(self, xy) -> float:
        while (
            self.next < len(self.points) - 1
            and math.dist(xy, self.points[self.next]) < self.PASSED_M
        ):
            self.next += 1
        rest = self.points[self.next :]
        return math.dist(xy, rest[0]) + sum(math.dist(a, b) for a, b in itertools.pairwise(rest))
