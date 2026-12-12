"""Start the fleet side of the orchestrator: the ROSBridge client and the dispatcher (split out of main.py;
wiring, so it may import every layer)."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Awaitable, Callable

from fastapi import FastAPI

from helpers.config import get_settings
from models import Database
from stores.redis import RedisStore
from stores.ros import RosBridgeStore
from stores.ros.pick_store import PickStore
from stores.topo import TopoGraphStore
from tasks.dispatcher import Dispatcher
from tasks.heartbeat import HeartbeatMonitor

logger = logging.getLogger(__name__)


async def stop_service(stop: Callable[[], Awaitable[None]]) -> None:
    with contextlib.suppress(Exception):
        await stop()


async def start_fleet(
    app: FastAPI,
    services: contextlib.AsyncExitStack,
    db: Database,
    redis_client: RedisStore,
    topo_graph: TopoGraphStore,
    heartbeat_monitor: HeartbeatMonitor,
) -> None:
    settings = get_settings()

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
    services.push_async_callback(stop_service, rosbridge_client.disconnect)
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
        picker=PickStore(settings.ROSBRIDGE_WS_URL) if settings.ROBOT_CARGO else None,
    )
    services.push_async_callback(stop_service, dispatcher.stop)
    if db.pool is not None:
        await dispatcher.start()
        logger.info("Dispatcher background tasks started")
    app.state.dispatcher = dispatcher
