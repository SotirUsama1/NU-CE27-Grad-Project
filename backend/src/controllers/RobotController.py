from __future__ import annotations

import logging
from typing import Any

from helpers.fleet import fleet_profile
from models import Database
from models.enums import ResponseSignal
from stores.redis import RedisStore
from stores.ros import RosBridgeStore

from .BaseController import BaseController

logger = logging.getLogger(__name__)


class RobotController(BaseController):
    async def list_robots(self, db: Database) -> list[dict[str, Any]]:
        robots = await db.list_all_robots()
        return [
            {
                "id": r["id"],
                "status": r["status"],
                "current_node": r["current_node"],
                "robot_type": r.get("robot_type"),
                "capabilities": r.get("capabilities"),
                "specs": r.get("specs"),
                "x": r.get("x"),
                "y": r.get("y"),
                "yaw": r.get("yaw"),
                "assigned_mission_id": r.get("assigned_mission_id"),
                "updated_at": r.get("updated_at"),
            }
            for r in robots
        ]

    async def register_robot(
        self,
        robot_id: str,
        current_node: str | None,
        db: Database,
        rosbridge: RosBridgeStore | None = None,
        *,
        robot_type: str | None = None,
        capabilities: list[str] | None = None,
        specs: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        robot_id = robot_id.strip()
        if not robot_id:
            raise self.error(
                ResponseSignal.UNPROCESSABLE,
                detail="robot_id must not be empty.",
            )

        explicit = robot_type is not None or capabilities is not None or specs is not None
        # The fleet catalog is read only when the caller gave no profile of its own.
        profile = None if explicit else fleet_profile(robot_id)
        if profile is not None:
            # A robot of the simulated fleet registers with its real arm, payload and shelf reach.
            await db.register_robot(
                robot_id,
                current_node,
                profile["robot_type"],
                profile["capabilities"],
                profile["specs"],
            )
        elif not explicit:
            await db.register_robot(robot_id, current_node=current_node)
        else:
            await db.register_robot(robot_id, current_node, robot_type, capabilities, specs)
        if rosbridge is not None:
            await rosbridge.subscribe_robot(robot_id)
        logger.info("Robot %s registered at node=%s", robot_id, current_node)

        robot = await db.get_robot(robot_id)
        if robot is None:
            raise self.error(ResponseSignal.NOT_FOUND, detail=f"Robot '{robot_id}' not found.")
        return {
            "id": robot["id"],
            "status": robot["status"],
            "current_node": robot["current_node"],
            "robot_type": robot.get("robot_type"),
            "capabilities": robot.get("capabilities"),
            "specs": robot.get("specs"),
        }

    async def resume_robot(self, robot_id: str, db: Database, redis: RedisStore) -> dict[str, Any]:
        robot = await db.get_robot(robot_id)
        if robot is None:
            raise self.error(
                ResponseSignal.NOT_FOUND,
                detail=f"Robot '{robot_id}' not found.",
            )

        if robot["status"] != "MAINTENANCE":
            raise self.error(
                ResponseSignal.CONFLICT,
                detail=(
                    f"Robot '{robot_id}' is in status '{robot['status']}', "
                    "not MAINTENANCE. Only MAINTENANCE robots may be resumed."
                ),
            )

        await db.set_robot_status(robot_id, "IDLE")
        logger.info("Robot %s transitioned MAINTENANCE -> IDLE (resume)", robot_id)

        # Trigger the dispatcher so the now-IDLE robot can be assigned work
        # immediately rather than waiting for the next sweep.
        try:
            await redis.publish_robot_idle(robot_id)
        except Exception:  # noqa: BLE001
            logger.warning("Failed to notify dispatcher of %s IDLE; sweep will catch it.", robot_id)

        return {"id": robot_id, "status": "IDLE"}
