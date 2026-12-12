"""Redis connection and key helpers of RedisStore (split out of RedisStore.py)."""

from __future__ import annotations

from typing import Any

import redis.asyncio as aioredis

from helpers.config import get_settings
from stores.redis.lua import ACQUIRE_SEGMENT_LUA, RELEASE_SEGMENT_LUA, RENEW_SEGMENT_LUA


class RedisBase:
    """The Redis connection, its registered Lua scripts and the key names."""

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
