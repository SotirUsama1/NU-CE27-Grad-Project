"""FastAPI providers for the process-wide services started by the lifespan."""

from typing import Annotated

from fastapi import Depends, Request

from helpers.config import Settings, get_settings
from models import Database
from stores.redis import RedisStore
from stores.ros import RosBridgeStore
from stores.topo import TopoGraphStore
from tasks.dispatcher import Dispatcher
from tasks.heartbeat import HeartbeatMonitor


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_redis(request: Request) -> RedisStore:
    return request.app.state.redis


def get_topo_graph(request: Request) -> TopoGraphStore:
    return request.app.state.topo_graph


def get_rosbridge(request: Request) -> RosBridgeStore | None:
    return getattr(request.app.state, "rosbridge", None)


def get_heartbeat_monitor(request: Request) -> HeartbeatMonitor:
    return request.app.state.heartbeat_monitor


def get_dispatcher(request: Request) -> Dispatcher:
    return request.app.state.dispatcher


SettingsDep = Annotated[Settings, Depends(get_settings)]
DatabaseDep = Annotated[Database, Depends(get_db)]
RedisDep = Annotated[RedisStore, Depends(get_redis)]
TopoGraphDep = Annotated[TopoGraphStore, Depends(get_topo_graph)]
HeartbeatMonitorDep = Annotated[HeartbeatMonitor, Depends(get_heartbeat_monitor)]
RosBridgeDep = Annotated[RosBridgeStore | None, Depends(get_rosbridge)]
DispatcherDep = Annotated[Dispatcher, Depends(get_dispatcher)]
