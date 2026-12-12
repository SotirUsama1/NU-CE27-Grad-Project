"""A robot's status and its claimed tasks (split out of RobotModel)."""

from __future__ import annotations

from .BaseDataModel import BaseDataModel


class RobotStatusModel(BaseDataModel):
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
