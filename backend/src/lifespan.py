"""Start and stop the orchestrator's services: database, Redis, topo graph, heartbeat monitor, then the fleet
(fleet_services.py). Split out of main.py; wiring, so it may import every layer."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import FastAPI

from fleet_services import start_fleet, stop_service
from helpers.config import get_settings
from models import Database
from stores.redis import RedisStore
from stores.topo import TopoGraphStore
from tasks.heartbeat import HeartbeatMonitor

logger = logging.getLogger(__name__)


async def _connect(name: str, connect: Callable[[], Awaitable[None]]) -> None:
    try:
        await connect()
        logger.info("Connected to %s", name)
    except Exception as exc:  # noqa: BLE001
        logger.warning("%s connection deferred (%s)", name, exc)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Application lifespan: start up and shut down background services."""
    settings = get_settings()
    logger.info("Starting CyberScape orchestrator services...")

    async with contextlib.AsyncExitStack() as services:
        # 1. Database connection pool
        db = await Database.create_instance(None, settings)
        services.push_async_callback(stop_service, db.disconnect)
        await _connect("PostgreSQL pool", db.connect)
        app.state.db = db

        # 2. Redis client
        redis_client = RedisStore(settings.REDIS_URL)
        services.push_async_callback(stop_service, redis_client.disconnect)
        await _connect("Redis", redis_client.connect)
        app.state.redis = redis_client

        # 3. Topological Graph
        topo_graph = TopoGraphStore(settings.TOPO_MAP_PATH)
        try:
            topo_graph.ensure_loaded()
            logger.info(
                "Loaded TopoGraph from %s (%d nodes)", settings.TOPO_MAP_PATH, len(topo_graph.nodes)
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("TopoGraph loading deferred or partial (%s)", exc)
        app.state.topo_graph = topo_graph

        # 4. Heartbeat Monitor background task
        heartbeat_monitor = HeartbeatMonitor(
            db=db, redis_client=redis_client, topo_graph=topo_graph
        )
        services.push_async_callback(stop_service, heartbeat_monitor.stop)
        if db.pool is not None:
            await heartbeat_monitor.start()
            logger.info("HeartbeatMonitor background task started")
        app.state.heartbeat_monitor = heartbeat_monitor

        await start_fleet(app, services, db, redis_client, topo_graph, heartbeat_monitor)
        try:
            yield
        finally:
            logger.info("Shutting down CyberScape orchestrator services...")

    logger.info("All orchestrator services stopped.")
