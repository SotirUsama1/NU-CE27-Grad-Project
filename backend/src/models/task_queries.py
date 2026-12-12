"""Reading a mission's tasks, one task, and small task updates (split out of TaskModel)."""

from __future__ import annotations

from typing import Any

from .BaseDataModel import BaseDataModel


class TaskQueryModel(BaseDataModel):
    async def list_mission_tasks(self, mission_id: str) -> list[dict[str, Any]]:
        """Return every task of a mission, ordered by sequence_order."""
        async with self._require_pool().acquire() as conn:
            return [dict(row) for row in await self._fetch_mission_tasks(conn, mission_id)]

    @staticmethod
    async def _fetch_mission_tasks(conn, mission_id: str):
        return await conn.fetch(
            """
            SELECT id, mission_id, sequence_order, status, primitive_type, target_node,
                   params - 'navigation_failure' AS params, step_key, depends_on,
                   required_capability, affinity_group, assigned_robot_id, claimed_at, completed_at
            FROM tasks WHERE mission_id = $1
            ORDER BY sequence_order
            """,
            mission_id,
        )

    async def get_task(self, task_id: str) -> dict[str, Any] | None:
        """Return one task row (or ``None`` if unknown)."""
        async with self._require_pool().acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT id, mission_id, sequence_order, status, primitive_type,
                       target_node, params, step_key, depends_on, required_capability,
                       affinity_group, assigned_robot_id, claimed_at, completed_at
                FROM tasks WHERE id = $1
                """,
                task_id,
            )
            return dict(row) if row else None

    async def delete_tasks_from(self, mission_id: str, sequence_order: int) -> int:
        """Delete a mission's non-COMPLETED tasks from ``sequence_order`` on.

        Used by the supervisory REPLAN path: the failed task and any stale
        pending tail are replaced by a fresh sequence reusing those order
        numbers (COMPLETED tasks are kept for the claim-gating prefix).
        """
        async with self._require_pool().acquire() as conn:
            result = await conn.execute(
                """
                DELETE FROM tasks
                WHERE mission_id = $1 AND sequence_order >= $2
                  AND status <> 'COMPLETED'
                """,
                mission_id,
                int(sequence_order),
            )
            return int(result.split()[-1])

    async def increment_task_attempts(self, task_id: str) -> int:
        """Bump ``params.attempts`` and return the new count (0 if no task)."""
        async with self._require_pool().acquire() as conn:
            attempts = await conn.fetchval(
                """
                UPDATE tasks
                SET params = COALESCE(params, '{}'::jsonb)
                               || jsonb_build_object(
                                    'attempts',
                                    COALESCE((params->>'attempts')::int, 0) + 1),
                    updated_at = NOW()
                WHERE id = $1
                RETURNING (params->>'attempts')::int
                """,
                task_id,
            )
            return int(attempts or 0)
