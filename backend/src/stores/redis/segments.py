"""Acquire, release and renew a corridor segment and its junction slots in one atomic Lua turn (split out
of RedisStore.py)."""

from __future__ import annotations

from stores.redis.base import RedisBase


class SegmentLocks(RedisBase):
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
