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
            ["NAVIGATE", "INSPECT", "SCOUT"] if profile_type == "jackal" else ["NAVIGATE", "CARRY"]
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
