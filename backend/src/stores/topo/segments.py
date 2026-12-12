"""The edges of a path and of a segment between two Passing Junctions (split out of TopoGraphStore.py)."""

from __future__ import annotations

from stores.topo.routing import Routing


class Segments(Routing):
    def path_edges(
        self,
        source: str,
        target: str,
        excluded_edges: set[str] | None = None,
    ) -> list[dict]:
        """Return the ordered list of edge records along the shortest path.

        Each edge dict is oriented so that ``"from"`` is the current node and
        ``"to"`` is the next node along the path, matching the robot's actual
        direction of travel.
        """
        _, path = self.dijkstra(source, target, excluded_edges)
        edges: list[dict] = []
        for i in range(len(path) - 1):
            u, v = path[i], path[i + 1]
            key = self.edge_key(u, v)
            stored = self._edge_by_key.get(key)
            if stored is None:
                raise ValueError(f"No edge between {u} and {v}")
            edge = dict(stored)
            edge["from"] = u
            edge["to"] = v
            edges.append(edge)
        return edges

    # ------------------------------------------------------------------
    # Segment edges between two Passing Junctions
    # ------------------------------------------------------------------

    def segment_edges(
        self,
        u: str,
        v: str,
        excluded_edges: set[str] | None = None,
    ) -> dict:
        """Return the sequence of edges and target junction between two nodes.

        Typically used between two Passing Junctions to plan a corridor
        traversal while respecting quarantined edges.

        Returns:
            ``{"edges": [...], "target": str, "total_weight": float}``
        """
        total_weight, _path = self.dijkstra(u, v, excluded_edges)
        edge_list = self.path_edges(u, v, excluded_edges)
        return {
            "edges": edge_list,
            "target": v,
            "total_weight": total_weight,
        }

    # ------------------------------------------------------------------
    # Location summary for prompt grounding
    # ------------------------------------------------------------------
