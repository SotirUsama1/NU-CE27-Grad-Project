"""Topological graph model with Dijkstra routing for the CyberScape orchestrator.

Loads the generated ``topo_graph.json`` and provides:
  * an in-memory adjacency list,
  * Dijkstra shortest-path search supporting excluded (quarantined) edges,
  * ``segment_edges(u, v)`` for the sequence of edges between two Passing Junctions,
  * ``location_summary()`` for prompt grounding (no external ROS dependencies).
"""

from __future__ import annotations

from stores.topo.base import DEFAULT_TOPO_PATH
from stores.topo.locations import Locations, extract_relevant_location_summary
from stores.topo.segments import Segments

__all__ = ["DEFAULT_TOPO_PATH", "TopoGraphStore", "extract_relevant_location_summary"]


class TopoGraphStore(Segments, Locations):
    """In-memory topological graph of the warehouse.

    Nodes are identified by string IDs. Each node carries coordinates,
    capacity, and a type (``aisle``, ``junction``, ``box``). Edges are
    undirected with a Euclidean weight, a normalized lock key, and a
    single-lane flag.
    """
