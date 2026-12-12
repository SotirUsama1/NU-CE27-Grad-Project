"""Robot telemetry: monitored robots and their pose and node (split out of RobotModel)."""

from __future__ import annotations

from typing import Any

from .BaseDataModel import BaseDataModel


class RobotTelemetryModel(BaseDataModel):
    async def get_monitored_robots(self) -> list[dict[str, Any]]:
        """Return robots subject to liveness monitoring (not QUARANTINED/MAINTENANCE)."""
        async with self._require_pool().acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, status, current_node, sim_time_last_seen
                FROM robots
                WHERE status IN ('IDLE', 'BUSY', 'UNRESPONSIVE')
                ORDER BY id
                """
            )
            return [dict(r) for r in rows]

    async def update_robot_telemetry(
        self,
        robot_id: str,
        x: float | None = None,
        y: float | None = None,
        yaw: float | None = None,
        sim_time: float | None = None,
        current_node: str | None = None,
    ) -> None:
        """Record the latest robot position telemetry.

        ``sim_time`` is the SIMULATION timestamp (Gazebo ``/clock``) of the
        heartbeat, stored as ``sim_time_last_seen``. ``None`` fields leave the
        previously recorded value untouched (COALESCE).
        """
        async with self._require_pool().acquire() as conn:
            await conn.execute(
                """
                UPDATE robots
                SET x = COALESCE($2::real, x),
                    y = COALESCE($3::real, y),
                    yaw = COALESCE($4::real, yaw),
                    sim_time_last_seen = COALESCE($5::double precision, sim_time_last_seen),
                    current_node = COALESCE($6::text, current_node),
                    updated_at = NOW()
                WHERE id = $1
                """,
                robot_id,
                x,
                y,
                yaw,
                sim_time,
                current_node,
            )
