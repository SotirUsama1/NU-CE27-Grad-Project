"""The topo graph loaded: nodes, edges, adjacency, and the queries on them (split out of TopoGraphStore.py)."""

from __future__ import annotations

import json
import os
from collections import defaultdict
from typing import Self

DEFAULT_TOPO_PATH = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "data", "topo_graph.json"
)


class TopoBase:
    """In-memory topological graph of the warehouse.

    Nodes are identified by string IDs. Each node carries coordinates,
    capacity, and a type (``aisle``, ``junction``, ``box``). Edges are
    undirected with a Euclidean weight, a normalized lock key, and a
    single-lane flag.
    """

    def __init__(self, topo_path: str | None = None):
        self.topo_path = topo_path or (
            DEFAULT_TOPO_PATH if os.path.isfile(DEFAULT_TOPO_PATH) else "data/topo_graph.json"
        )
        self.nodes: dict[str, dict] = {}
        self.edges: list[dict] = []
        self._adjacency: dict[str, list[dict]] = defaultdict(list)
        self._edge_by_key: dict[str, dict] = {}
        self._loaded = False

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------

    def load(self, topo_path: str | None = None) -> Self:
        """Load the graph from a ``topo_graph.json`` file."""
        path = topo_path or self.topo_path
        with open(path, "r") as fh:
            data = json.load(fh)

        self.nodes = data["nodes"]
        self.edges = data["edges"]
        self._adjacency = defaultdict(list)
        self._edge_by_key = {}

        for edge in self.edges:
            u, v = edge["from"], edge["to"]
            key = edge["key"]
            self._adjacency[u].append(edge)
            self._adjacency[v].append({**edge, "from": v, "to": u})
            self._edge_by_key[key] = edge

        self._loaded = True
        return self

    def ensure_loaded(self) -> Self:
        """Load the graph on first use if not already loaded."""
        if not self._loaded:
            self.load()
        return self

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def node(self, node_id: str) -> dict:
        """Return the node record for ``node_id``."""
        self.ensure_loaded()
        if node_id not in self.nodes:
            raise KeyError(f"Unknown node: {node_id}")
        return self.nodes[node_id]

    def neighbors(self, node_id: str) -> list[dict]:
        """Return outgoing edge records for ``node_id``."""
        self.ensure_loaded()
        return list(self._adjacency.get(node_id, []))

    def edge_key(self, u: str, v: str) -> str:
        """Return the normalized undirected lock key for an edge."""
        return "lock:edge:" + "_".join(sorted([u, v]))
