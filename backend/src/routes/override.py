from typing import Any

from fastapi import APIRouter

from controllers.OverrideController import OverrideController
from helpers.dependencies import HeartbeatMonitorDep, RedisDep, SettingsDep, TopoGraphDep

from .schemes.override_schemes import OverrideRequest

router = APIRouter(prefix="/override", tags=["override"])


@router.post("")
async def clear_quarantine(
    body: OverrideRequest,
    settings: SettingsDep,
    redis: RedisDep,
    topo: TopoGraphDep,
    monitor: HeartbeatMonitorDep,
) -> dict[str, Any]:
    """Clear the quarantine on ``node`` and resume normal routing.

    Steps
    -----
    1. Validate admin_token.
    2. Look up the quarantined node's incident edge lock keys from the
       topological graph.
    3. Clear the quarantine markers in Redis (node + all incident edges).
    4. Remove the edges from the heartbeat monitor's excluded set so Dijkstra
       can route through them again immediately.
    5. Notify the dispatcher so IDLE robots can be re-scheduled right away.
    """
    return await OverrideController(settings).clear_quarantine(
        body.node, body.admin_token, redis, topo, monitor
    )
