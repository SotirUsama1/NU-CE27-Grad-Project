"""Atomic Redis segment locking for the CyberScape orchestrator.

Phase 4: Corridor segments and Passing Junction capacity are reserved in a
single atomic Lua turn (``EVALSHA``), using normalized undirected keys:

  * edge lock:      ``lock:edge:{min(u,v)}_{max(u,v)}``   (string = owner id)
  * junction slot:  ``lock:junction:{node}``             (hash: robot -> 1)
  * quarantine:     ``quarantine:node:{node}``,
                    ``quarantine:edge:{lock_key}``

Concurrency rules enforced inside the scripts (all-or-nothing):
  * an edge lock held by ANOTHER robot blocks acquisition,
  * a quarantined node or edge blocks acquisition,
  * the destination junction admits at most ``capacity`` distinct robots
    (re-entrant for a robot that already holds a slot),
  * release/renew only touch keys (or slots) owned by the calling robot.
"""

from __future__ import annotations

import json

from stores.redis.segments import SegmentLocks

CHANNEL_MISSION_NEW = "cyberscape:mission:new"
CHANNEL_NAV2_FAILURE = "cyberscape:failure:nav2"
CHANNEL_ROBOT_IDLE = "cyberscape:robot:idle"
CHANNEL_SEGMENT_RELEASED = "cyberscape:segment:released"


class RedisStore(SegmentLocks):
    """Async Redis wrapper with atomic Lua segment-locking primitives."""

    async def publish_segment_released(self, node: str) -> int:
        """Broadcast a corridor release event on Redis Pub/Sub."""
        redis = self._require_connected()
        return await redis.publish(CHANNEL_SEGMENT_RELEASED, node)

    async def publish_mission_new(self, mission_id: str) -> int:
        """Notify the dispatcher that a mission's tasks are ready to claim.

        The agent worker's execution node calls this after persisting a task
        sequence; the dispatcher (and worker echo) both listen on
        ``cyberscape:mission:new``.
        """
        redis = self._require_connected()
        return await redis.publish(CHANNEL_MISSION_NEW, json.dumps({"mission_id": mission_id}))

    async def publish_robot_idle(self, robot_id: str) -> int:
        """Broadcast a robot IDLE transition on Redis Pub/Sub."""
        redis = self._require_connected()
        return await redis.publish(CHANNEL_ROBOT_IDLE, robot_id)

    async def publish_nav2_failure(self, payload: dict) -> int:
        """Forward a task-scoped navigation failure to the supervisor.

        ``payload`` carries the ``FailureContext`` fields plus ``task_id``,
        ``mission_id`` and ``attempts`` (see langgraph/worker.py).
        """
        redis = self._require_connected()
        return await redis.publish(CHANNEL_NAV2_FAILURE, json.dumps(payload))

    # ------------------------------------------------------------------
    # Quarantine (Tier 2 safety state)
    # ------------------------------------------------------------------

    async def set_quarantine(self, node: str, edges: list[str]) -> None:
        """Quarantine ``node`` and its incident edges (persists until cleared)."""
        redis = self._require_connected()
        pipe = redis.pipeline(transaction=True)
        pipe.set(self._quarantine_node_key(node), "1")
        for edge_key in edges:
            pipe.set(self._quarantine_edge_key(edge_key), "1")
        await pipe.execute()

    async def clear_quarantine(self, node: str, edges: list[str]) -> None:
        """Lift a quarantine (administrative override)."""
        redis = self._require_connected()
        pipe = redis.pipeline(transaction=True)
        pipe.delete(self._quarantine_node_key(node))
        for edge_key in edges:
            pipe.delete(self._quarantine_edge_key(edge_key))
        await pipe.execute()

    async def is_node_quarantined(self, node: str) -> bool:
        """True when ``node`` is currently quarantined."""
        redis = self._require_connected()
        return bool(await redis.exists(self._quarantine_node_key(node)))
