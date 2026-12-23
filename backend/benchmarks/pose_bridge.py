"""The benchmark's rosbridge client, with robot positions written to the robots table as in the backend
(fleet_services._on_pose), so the planner and the supervisor see where each robot is now (Part B)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from stores.ros.RosBridgeStore import RosBridgeStore

logger = logging.getLogger(__name__)
# a run sends its mission right after subscribing: wait this long for each robot's position
FIRST_POSE_S = 5.0


class PoseBridge(RosBridgeStore):
    async def subscribe_robot(self, namespace: str, traffic: bool = False) -> None:
        await super().subscribe_robot(namespace, traffic)
        for _ in range(int(FIRST_POSE_S / 0.1)):
            if namespace in self.poses:
                return
            await asyncio.sleep(0.1)
        logger.warning(
            "no position from %s in %.0f s: the planner gets only current_node",
            namespace,
            FIRST_POSE_S,
        )


def pose_bridge(url: str, topo: Any, redis: Any, db: Any) -> RosBridgeStore:
    written: set[str] = set()

    async def on_pose(robot_id: str, x: float, y: float, yaw: float) -> None:
        await db.update_robot_telemetry(robot_id, x=x, y=y, yaw=yaw)
        # once per robot, so a run log shows the positions reach the table
        if robot_id not in written:
            written.add(robot_id)
            logger.info("first position of %s written: x %.2f y %.2f", robot_id, x, y)

    return PoseBridge(url=url, topo_graph=topo, redis_client=redis, on_pose=on_pose)
