from __future__ import annotations

from typing import Any

from .BaseDataModel import BaseDataModel


class RobotModel(BaseDataModel):
    async def register_robot(
        self,
        robot_id: str,
        current_node: str | None = None,
        robot_type: str | None = None,
        capabilities: list[str] | None = None,
        specs: dict[str, Any] | None = None,
    ) -> None:
        """Insert or update a robot's fleet record."""
        inferred_type = "jackal" if robot_id.lower().startswith("jackal") else "husky"
        profile_type = robot_type if robot_type is not None else inferred_type
        defaults = (
            ["NAVIGATE", "INSPECT", "SCOUT"]
            if profile_type == "jackal"
            else ["NAVIGATE", "TRANSPORT_HEAVY"]
        )
        profile_specs = {
            "max_payload_kg": 10 if profile_type == "jackal" else 50,
            "arm": "none",
            "supported_shapes": ["small_box"] if profile_type == "jackal" else ["box"],
        }
        async with self._require_pool().acquire() as conn:
            await conn.execute(
                """
                INSERT INTO robots (id, status, current_node, robot_type, capabilities, specs)
                VALUES ($1, 'IDLE', $2, $3, $4, $7)
                ON CONFLICT (id) DO UPDATE
                    SET current_node = EXCLUDED.current_node,
                        robot_type = CASE WHEN $5 THEN EXCLUDED.robot_type ELSE robots.robot_type END,
                        capabilities = CASE WHEN $6 THEN EXCLUDED.capabilities ELSE robots.capabilities END,
                        specs = CASE WHEN $8 THEN EXCLUDED.specs ELSE robots.specs END,
                        updated_at = NOW()
                """,
                robot_id,
                current_node,
                profile_type,
                defaults if capabilities is None else capabilities,
                robot_type is not None,
                robot_type is not None or capabilities is not None,
                profile_specs if specs is None else specs,
                specs is not None or robot_type is not None,
            )

    async def get_robot(self, robot_id: str) -> dict[str, Any] | None:
        """Return one robot record (or ``None`` if unknown)."""
        async with self._require_pool().acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT id, status, current_node, x, y, yaw,
                       sim_time_last_seen, assigned_mission_id, robot_type, capabilities, specs
                FROM robots WHERE id = $1
                """,
                robot_id,
            )
            return dict(row) if row else None

    async def list_all_robots(self) -> list[dict[str, Any]]:
        """Return all robots in the fleet table."""
        async with self._require_pool().acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, status, current_node, x, y, yaw,
                       sim_time_last_seen, assigned_mission_id, updated_at, created_at,
                       robot_type, capabilities, specs
                FROM robots
                ORDER BY id
                """
            )
            return [dict(r) for r in rows]

    async def list_idle_robots(self) -> list[dict[str, Any]]:
        """Return all IDLE robots with their last known topological node."""
        async with self._require_pool().acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, current_node, robot_type, capabilities, specs
                FROM robots
                WHERE status = 'IDLE'
                ORDER BY id
                """
            )
            return [dict(r) for r in rows]

    async def set_robot_status(self, robot_id: str, status: str) -> None:
        """Set a robot's fleet status (IDLE, BUSY, UNRESPONSIVE, ...)."""
        async with self._require_pool().acquire() as conn:
            await conn.execute(
                """
                UPDATE robots SET status = $2, updated_at = NOW() WHERE id = $1
                """,
                robot_id,
                status,
            )

    async def release_busy_robot(self, robot_id: str) -> bool:
        pool = self._require_pool()
        return bool(
            await pool.fetchval(
                """
            UPDATE robots SET status = 'IDLE', updated_at = NOW()
            WHERE id = $1 AND status = 'BUSY' AND NOT EXISTS (
                SELECT 1 FROM tasks WHERE assigned_robot_id = $1
                  AND (status = 'CLAIMED' OR (status = 'FAILED' AND params ? 'navigation_failure'))
            )
            RETURNING TRUE
            """,
                robot_id,
            )
        )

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

    async def unclaim_robot_tasks(self, robot_id: str) -> int:
        """Release every CLAIMED task of ``robot_id`` back to the pool.

        Used when a robot becomes QUARANTINED: its in-flight primitives can
        no longer progress, so they are reset to PENDING (with the robot pin
        cleared) and re-dispatched to the rest of the fleet.
        """
        async with self._require_pool().acquire() as conn:
            result = await conn.execute(
                """
                UPDATE tasks
                SET status = 'PENDING',
                    assigned_robot_id = NULL,
                    claimed_at = NULL,
                    updated_at = NOW()
                WHERE assigned_robot_id = $1 AND status = 'CLAIMED'
                """,
                robot_id,
            )
            return int(result.split()[-1])

    async def count_claimed_tasks(self, robot_id: str) -> int:
        """Count tasks currently CLAIMED by ``robot_id``."""
        async with self._require_pool().acquire() as conn:
            return int(
                await conn.fetchval(
                    """
                    SELECT COUNT(*) FROM tasks
                    WHERE assigned_robot_id = $1 AND status = 'CLAIMED'
                    """,
                    robot_id,
                )
            )
