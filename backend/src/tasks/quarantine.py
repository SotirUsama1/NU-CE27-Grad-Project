"""Tier 2 of the heartbeat monitor: quarantine a silent robot, its last node and the node's edges (split out of
heartbeat.py)."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


async def quarantine(db, redis, topo_graph, robot_id: str, node: str | None) -> list[str]:
    """Mark the robot QUARANTINED, give its tasks back, lock its node in Redis; the edge keys to exclude from
    routing."""
    await db.set_robot_status(robot_id, "QUARANTINED")
    await db.unclaim_robot_tasks(robot_id)

    edge_keys: list[str] = []
    if node is not None and topo_graph is not None:
        try:
            graph = topo_graph.ensure_loaded()
            edge_keys = [edge["key"] for edge in graph.neighbors(node)]
        except KeyError:
            edge_keys = []

    if node is not None:
        await redis.set_quarantine(node, edge_keys)
    logger.warning(
        "Robot %s QUARANTINED at node %s (%d edges excluded from routing)",
        robot_id,
        node,
        len(edge_keys),
    )
    return edge_keys
