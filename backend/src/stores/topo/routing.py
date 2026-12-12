"""Dijkstra shortest paths over the topo graph, around excluded (quarantined) edges (split out of
TopoGraphStore.py)."""

from __future__ import annotations

import heapq

from stores.topo.base import TopoBase


class Routing(TopoBase):
    def dijkstra(
        self,
        source: str,
        target: str,
        excluded_edges: set[str] | None = None,
    ) -> tuple[float, list[str]]:
        """Dijkstra shortest path from ``source`` to ``target``.

        Args:
            source: Start node ID.
            target: Goal node ID.
            excluded_edges: Set of normalized lock keys to skip (quarantines).

        Returns:
            ``(total_weight, path)`` where ``path`` is a list of node IDs
            from source to target. Raises ``ValueError`` if no path exists.
        """
        self.ensure_loaded()
        excluded = excluded_edges or set()

        if source not in self.nodes:
            raise KeyError(f"Unknown source node: {source}")
        if target not in self.nodes:
            raise KeyError(f"Unknown target node: {target}")

        dist: dict[str, float] = {source: 0.0}
        prev: dict[str, str | None] = {source: None}
        visited: set[str] = set()
        heap: list[tuple[float, str]] = [(0.0, source)]

        while heap:
            d, u = heapq.heappop(heap)
            if u in visited:
                continue
            visited.add(u)
            if u == target:
                break
            for edge in self._adjacency.get(u, []):
                v = edge["to"]
                if v in visited:
                    continue
                key = edge["key"]
                if key in excluded:
                    continue
                nd = d + edge["weight"]
                if nd < dist.get(v, float("inf")):
                    dist[v] = nd
                    prev[v] = u
                    heapq.heappush(heap, (nd, v))

        if target not in dist:
            raise ValueError(f"No path from {source} to {target}")

        # Reconstruct path
        path: list[str] = []
        cur: str | None = target
        while cur is not None:
            path.append(cur)
            cur = prev[cur]
        path.reverse()
        return dist[target], path

    def shortest_path(
        self,
        source: str,
        target: str,
        excluded_edges: set[str] | None = None,
    ) -> list[str]:
        """Return the node-ID shortest path from ``source`` to ``target``."""
        _, path = self.dijkstra(source, target, excluded_edges)
        return path
