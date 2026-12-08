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
from typing import Any

import redis.asyncio as aioredis

from helpers.config import get_settings

# ---------------------------------------------------------------------------
# Lua scripts
# ---------------------------------------------------------------------------

# Acquire layout: edges, their quarantine keys, junctions, their quarantine keys.
# ARGV: robot, TTL milliseconds, edge count, then one capacity per junction.
ACQUIRE_SEGMENT_LUA = """
local robot, ttl, n = ARGV[1], ARGV[2], tonumber(ARGV[3])
local m = #ARGV - 3
for i = 1, n do
    local owner = redis.call('GET', KEYS[i])
    if (owner and owner ~= robot) or redis.call('EXISTS', KEYS[n+i]) == 1 then
        return 0
    end
end
for i = 1, m do
    local node = KEYS[2*n+i]
    if redis.call('EXISTS', KEYS[2*n+m+i]) == 1 or
       (redis.call('HEXISTS', node, robot) == 0 and
        redis.call('HLEN', node) >= tonumber(ARGV[3+i])) then
        return 0
    end
end
for i = 1, n do
    redis.call('SET', KEYS[i], robot, 'PX', ttl)
end
for i = 1, m do
    local node = KEYS[2*n+i]
    redis.call('HSET', node, robot, '1')
    redis.call('PEXPIRE', node, ttl)
end
return 1
"""

# Release and renewal both take edges followed by all held junctions.
RELEASE_SEGMENT_LUA = """
local robot, n = ARGV[1], tonumber(ARGV[2])
local released = 0
for i = 1, n do
    if redis.call('GET', KEYS[i]) == robot then
        released = released + redis.call('DEL', KEYS[i])
    end
end
for i = n+1, #KEYS do
    redis.call('HDEL', KEYS[i], robot)
end
return released
"""

RENEW_SEGMENT_LUA = """
local robot, ttl, n = ARGV[1], ARGV[2], tonumber(ARGV[3])
for i = 1, n do
    if redis.call('GET', KEYS[i]) ~= robot then return 0 end
end
for i = n+1, #KEYS do
    if redis.call('HEXISTS', KEYS[i], robot) == 0 then return 0 end
end
for i = 1, #KEYS do redis.call('PEXPIRE', KEYS[i], ttl) end
return 1
"""


CHANNEL_MISSION_NEW = "cyberscape:mission:new"
CHANNEL_NAV2_FAILURE = "cyberscape:failure:nav2"
CHANNEL_ROBOT_IDLE = "cyberscape:robot:idle"
CHANNEL_SEGMENT_RELEASED = "cyberscape:segment:released"


class RedisStore:
    """Async Redis wrapper with atomic Lua segment-locking primitives."""

    def __init__(self, redis_url: str | None = None) -> None:
        self.redis_url = redis_url or get_settings().REDIS_URL
        self.redis: aioredis.Redis | None = None
        self._acquire_script: Any | None = None
        self._release_script: Any | None = None
        self._renew_script: Any | None = None

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------

    async def connect(self) -> None:
        """Create the async Redis client and register the Lua scripts."""
        self.redis = aioredis.from_url(self.redis_url, decode_responses=True)
        self._acquire_script = self.redis.register_script(ACQUIRE_SEGMENT_LUA)
        self._release_script = self.redis.register_script(RELEASE_SEGMENT_LUA)
        self._renew_script = self.redis.register_script(RENEW_SEGMENT_LUA)

    async def disconnect(self) -> None:
        if self.redis is not None:
            await self.redis.aclose()
            self.redis = None
            self._acquire_script = None
            self._release_script = None
            self._renew_script = None

    def _require_connected(self) -> aioredis.Redis:
        if self.redis is None:
            raise RuntimeError("Redis client is not connected")
        return self.redis

    # ------------------------------------------------------------------
    # Key helpers (normalized undirected keys)
    # ------------------------------------------------------------------

    @staticmethod
    def edge_lock_key(u: str, v: str) -> str:
        """Normalized undirected lock key: lock:edge:{min(u,v)}_{max(u,v)}."""
        return "lock:edge:" + "_".join(sorted([u, v]))

    @staticmethod
    def junction_key(node: str) -> str:
        return f"lock:junction:{node}"

    @staticmethod
    def _quarantine_edge_key(edge_key: str) -> str:
        return f"quarantine:edge:{edge_key}"

    @staticmethod
    def _quarantine_node_key(node: str) -> str:
        return f"quarantine:node:{node}"

    def _segment_keys(
        self, edges: list[str], destination: str | None, junctions: tuple[str, ...]
    ) -> list[str]:
        nodes = dict.fromkeys((*junctions, destination))
        return [*edges, *(self.junction_key(n) for n in nodes if n is not None)]

    # ------------------------------------------------------------------
    # Segment locking primitives
    # ------------------------------------------------------------------

    async def acquire_segment_lock(
        self,
        robot_id: str,
        edge_keys: list[str],
        junction_node: str,
        ttl: float,
        junction_capacity: int = 2,
        via_junctions: dict[str, int] | None = None,
    ) -> bool:
        """Atomically reserve corridor edges and destination junction capacity.

        Succeeds only if every edge is free (or already owned by this robot),
        nothing is quarantined, and the junction has a free slot. On success
        all locks carry a rolling TTL of ``ttl`` seconds.
        """
        self._require_connected()
        capacities = {**(via_junctions or {}), junction_node: junction_capacity}
        keys = [
            *edge_keys,
            *(self._quarantine_edge_key(k) for k in edge_keys),
            *(self.junction_key(j) for j in capacities),
            *(self._quarantine_node_key(j) for j in capacities),
        ]
        args = [robot_id, int(ttl * 1000), len(edge_keys), *capacities.values()]
        assert self._acquire_script is not None
        result = await self._acquire_script(keys=keys, args=args)
        return int(result) == 1

    async def release_segment_lock(
        self,
        robot_id: str,
        edge_keys: list[str],
        junction_node: str | None = None,
        via_junctions: tuple[str, ...] = (),
    ) -> int:
        """Release edges owned by ``robot_id`` (ownership verified in Lua).

        Foreign locks are never touched. When ``junction_node`` is given the
        robot's junction slot is freed as well. Returns the number of edges
        actually released.
        """
        self._require_connected()
        keys = self._segment_keys(edge_keys, junction_node, via_junctions)
        args = [robot_id, len(edge_keys)]
        assert self._release_script is not None
        result = await self._release_script(keys=keys, args=args)
        return int(result)

    async def renew_segment_lease(
        self,
        robot_id: str,
        edge_keys: list[str],
        ttl: float,
        junction_node: str | None = None,
        via_junctions: tuple[str, ...] = (),
    ) -> bool:
        """Rolling lease renewal of owned segment locks.

        Returns ``True`` only when every edge lock is still owned by
        ``robot_id`` (and, when ``junction_node`` is given, the junction slot
        is still held). A ``False`` return means the lease lapsed and the
        segment must be re-acquired.
        """
        self._require_connected()
        keys = self._segment_keys(edge_keys, junction_node, via_junctions)
        args = [robot_id, int(ttl * 1000), len(edge_keys)]
        assert self._renew_script is not None
        return bool(await self._renew_script(keys=keys, args=args))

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
