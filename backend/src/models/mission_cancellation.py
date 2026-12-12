"""Cancelling a mission: freeze it, then close it and release its stopped robots (split out of MissionModel)."""

from __future__ import annotations

from typing import Any

from .BaseDataModel import BaseDataModel
from .MissionModel import TERMINAL_MISSION_STATES


class MissionCancellationModel(BaseDataModel):
    async def begin_mission_cancellation(
        self, mission_id: str
    ) -> tuple[str | None, list[dict[str, Any]]]:
        """Freeze dispatch and recovery while the active robot stops."""
        async with self._require_pool().acquire() as conn, conn.transaction():
            status = await conn.fetchval(
                "SELECT status FROM missions WHERE id = $1 FOR NO KEY UPDATE", mission_id
            )
            if status is None or status in TERMINAL_MISSION_STATES:
                return status, []
            await conn.execute(
                "UPDATE missions SET status = 'CANCELING', updated_at = NOW() WHERE id = $1",
                mission_id,
            )
            active = await conn.fetch(
                """
                SELECT id, status, assigned_robot_id FROM tasks WHERE mission_id = $1
                  AND assigned_robot_id IS NOT NULL AND
                  (status = 'CLAIMED' OR (status = 'FAILED' AND params ? 'navigation_failure'))
                """,
                mission_id,
            )
            return "CANCELING", [dict(row) for row in active]

    async def finish_mission_cancellation(self, mission_id: str, robots: list[str]) -> list[str]:
        """Close the mission and its unfinished tasks and release verified stopped robots."""
        async with self._require_pool().acquire() as conn, conn.transaction():
            changed = await conn.fetchval(
                """
                UPDATE missions SET status = 'CANCELED', updated_at = NOW()
                WHERE id = $1 AND status = 'CANCELING' RETURNING TRUE
                """,
                mission_id,
            )
            if not changed:
                return []
            await conn.execute(
                """
                UPDATE tasks SET status = 'CANCELED', assigned_robot_id = NULL, claimed_at = NULL,
                    params = params - 'navigation_failure', updated_at = NOW()
                WHERE mission_id = $1 AND status IN ('PENDING', 'CLAIMED', 'FAILED')
                """,
                mission_id,
            )
            released = await conn.fetch(
                """
                UPDATE robots r SET status = 'IDLE', assigned_mission_id = NULL, updated_at = NOW()
                WHERE r.id = ANY($1::text[]) AND r.status = 'BUSY'
                  AND (r.assigned_mission_id IS NULL OR r.assigned_mission_id = $2)
                  AND NOT EXISTS (
                      SELECT 1 FROM tasks t WHERE t.assigned_robot_id = r.id
                        AND (t.status = 'CLAIMED' OR
                            (t.status = 'FAILED' AND t.params ? 'navigation_failure'))
                  )
                RETURNING r.id
                """,
                robots,
                mission_id,
            )
            return [row["id"] for row in released]
