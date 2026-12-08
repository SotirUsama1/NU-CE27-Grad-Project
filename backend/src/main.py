"""FastAPI entry point for the CyberScape orchestrator."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from helpers.config import get_settings
from models import Database
from routes import base_router, missions_router, override_router, robots_router
from stores.redis import RedisStore
from stores.ros import RosBridgeStore
from stores.topo import TopoGraphStore
from tasks.dispatcher import Dispatcher
from tasks.heartbeat import HeartbeatMonitor

logger = logging.getLogger(__name__)

# Paths exempt from X-API-Key header authentication:
# - /health: liveness probe for Docker / Kubernetes / load balancers
# - /docs, /redoc, /openapi.json: interactive OpenAPI documentation
# - /override: emergency terminal endpoint authenticating via body.admin_token
UNAUTHENTICATED_PATHS = {
    "/health",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/override",
}


async def _stop_service(stop: Callable[[], Awaitable[None]]) -> None:
    with contextlib.suppress(Exception):
        await stop()


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Application lifespan: start up and shut down background services."""
    settings = get_settings()
    logger.info("Starting CyberScape orchestrator services...")

    async with contextlib.AsyncExitStack() as services:
        # 1. Database connection pool
        db = await Database.create_instance(None, settings)
        services.push_async_callback(_stop_service, db.disconnect)
        try:
            await db.connect()
            logger.info("Connected to PostgreSQL pool")
        except Exception as exc:  # noqa: BLE001
            logger.warning("PostgreSQL connection deferred (%s)", exc)
        app.state.db = db

        # 2. Redis client
        redis_client = RedisStore(settings.REDIS_URL)
        services.push_async_callback(_stop_service, redis_client.disconnect)
        try:
            await redis_client.connect()
            logger.info("Connected to Redis")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Redis connection deferred (%s)", exc)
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
            db=db,
            redis_client=redis_client,
            topo_graph=topo_graph,
        )
        services.push_async_callback(_stop_service, heartbeat_monitor.stop)
        if db.pool is not None:
            await heartbeat_monitor.start()
            logger.info("HeartbeatMonitor background task started")
        app.state.heartbeat_monitor = heartbeat_monitor

        # 5. ROSBridge WebSocket client (best-effort; non-fatal if Gazebo/ROS is offline)
        async def _on_heartbeat(
            robot_id: str,
            sim_time: float,
            x: float | None,
            y: float | None,
            yaw: float | None,
        ) -> None:
            await heartbeat_monitor.record_heartbeat(robot_id, sim_time)

        async def _on_pose(robot_id: str, x: float, y: float, yaw: float) -> None:
            await db.update_robot_telemetry(robot_id, x=x, y=y, yaw=yaw)

        rosbridge_client = RosBridgeStore(
            url=settings.ROSBRIDGE_WS_URL,
            topo_graph=topo_graph,
            on_heartbeat=_on_heartbeat,
            on_pose=_on_pose,
            redis_client=redis_client,
        )
        services.push_async_callback(_stop_service, rosbridge_client.disconnect)
        if db.pool is not None:
            for robot in await db.list_all_robots():
                await rosbridge_client.subscribe_robot(robot["id"])
        rosbridge_client.start()
        app.state.rosbridge = rosbridge_client

        # 6. Event-driven Dispatcher background tasks (sweep + pubsub + rosbridge execution)
        dispatcher = Dispatcher(
            db=db,
            redis_client=redis_client,
            topo_graph=topo_graph,
            excluded_edges=heartbeat_monitor.excluded_edges,
            rosbridge_client=rosbridge_client,
        )
        services.push_async_callback(_stop_service, dispatcher.stop)
        if db.pool is not None:
            await dispatcher.start()
            logger.info("Dispatcher background tasks started")
        app.state.dispatcher = dispatcher
        try:
            yield
        finally:
            logger.info("Shutting down CyberScape orchestrator services...")

    logger.info("All orchestrator services stopped.")


# ---------------------------------------------------------------------------
# FastAPI App Factory / Instance
# ---------------------------------------------------------------------------

app = FastAPI(
    title="CyberScape Orchestrator",
    description="Deterministic fast-loop orchestrator for multi-robot warehouse coordination.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def api_key_auth_middleware(request: Request, call_next):
    """Enforce X-API-Key header authentication on protected endpoints."""
    path = request.url.path.rstrip("/") or "/"
    if path in UNAUTHENTICATED_PATHS or path.startswith(("/docs", "/redoc")):
        return await call_next(request)

    api_key = request.headers.get("x-api-key")
    if not api_key or api_key != get_settings().AUTH_API_KEY:
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "Invalid or missing API key."},
        )
    return await call_next(request)


# ---------------------------------------------------------------------------
# Route Mounting
# ---------------------------------------------------------------------------

app.include_router(missions_router)
app.include_router(robots_router)
app.include_router(override_router)
app.include_router(base_router)
