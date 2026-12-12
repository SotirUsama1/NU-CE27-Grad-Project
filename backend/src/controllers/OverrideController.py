from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from helpers.config import Settings
from models.enums import ResponseSignal
from stores.redis import RedisStore
from stores.topo import TopoGraphStore

from .BaseController import BaseController

if TYPE_CHECKING:  # the type only: C6 constitution §1
    from tasks.heartbeat import HeartbeatMonitor

logger = logging.getLogger(__name__)


class OverrideController(BaseController):
    def __init__(self, app_settings: Settings) -> None:
        self.app_settings = app_settings

    async def clear_quarantine(
        self,
        node: str,
        admin_token: str,
        redis: RedisStore,
        topo: TopoGraphStore | None,
        monitor: HeartbeatMonitor | None,
    ) -> dict[str, Any]:
        if admin_token != self.app_settings.AUTH_API_KEY:
            raise self.error(
                ResponseSignal.FORBIDDEN,
                detail="Invalid admin token.",
            )

        node = node.strip()
        if not node:
            raise self.error(
                ResponseSignal.UNPROCESSABLE,
                detail="node must not be empty.",
            )

        # Confirm node is currently quarantined (best-effort check)
        try:
            quarantined = await redis.is_node_quarantined(node)
        except Exception:  # noqa: BLE001
            quarantined = True  # assume it is and proceed anyway

        if not quarantined:
            raise self.error(
                ResponseSignal.CONFLICT,
                detail=f"Node '{node}' is not currently quarantined.",
            )

        # Resolve incident edge lock keys from the topological map
        edge_keys: list[str] = []
        if topo is not None:
            try:
                graph = topo.ensure_loaded()
                edge_keys = [edge["key"] for edge in graph.neighbors(node)]
            except Exception:  # noqa: BLE001
                edge_keys = []

        # Clear quarantine in Redis
        try:
            await redis.clear_quarantine(node, edge_keys)
        except Exception as exc:
            logger.error("Failed to clear quarantine for node %s: %s", node, exc)
            raise self.error(
                ResponseSignal.SERVICE_UNAVAILABLE,
                detail="Redis unavailable; quarantine not cleared.",
            ) from exc

        logger.warning(
            "ADMIN OVERRIDE: quarantine cleared for node=%s (%d edges)", node, len(edge_keys)
        )

        # Sync the heartbeat monitor's excluded edges
        if monitor is not None:
            monitor.excluded_edges.difference_update(edge_keys)

        # Trigger the dispatcher so routing can resume immediately
        try:
            await redis.publish_segment_released(node)
        except Exception:  # noqa: BLE001
            logger.warning("Failed to notify dispatcher after clearing quarantine on %s", node)

        return {
            "cleared": True,
            "node": node,
            "edges_released": len(edge_keys),
        }
