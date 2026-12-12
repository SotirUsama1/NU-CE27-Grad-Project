"""Navigation failures of tasks: record them, list the pending ones, resolve them with a supervisory decision
(split out of TaskModel)."""

from __future__ import annotations

from typing import Any

from .BaseDataModel import BaseDataModel


class TaskFailureModel(BaseDataModel):
    async def record_task_failure(self, failure: dict[str, Any]) -> bool:
        """Record a failure and the event needed to recover it in one update."""
        pool = self._require_pool()
        return bool(
            await pool.fetchval(
                """
            UPDATE tasks
            SET status = 'FAILED', updated_at = NOW(),
                params = COALESCE(params, '{}'::jsonb) || jsonb_build_object('navigation_failure', $4::jsonb)
            WHERE id = $1 AND mission_id = $2 AND assigned_robot_id = $3 AND status = 'CLAIMED'
            RETURNING TRUE
            """,
                failure["task_id"],
                failure["mission_id"],
                failure["robot_id"],
                failure,
            )
        )

    async def list_pending_failures(self) -> list[dict[str, Any]]:
        rows = await self._require_pool().fetch("""
            SELECT params->'navigation_failure' AS failure FROM tasks
            WHERE status = 'FAILED' AND params ? 'navigation_failure'
            ORDER BY updated_at, id
        """)
        return [row["failure"] for row in rows]

    async def resolve_task_failure(self, failure: dict[str, Any], decision: str) -> bool:
        """Apply a decision only to the current failure event and release its assignment."""
        pool = self._require_pool()
        mission_id, robot_id = failure["mission_id"], failure["robot_id"]
        retry = decision == "RETRY"
        canceled = decision == "CANCELED"
        async with pool.acquire() as conn, conn.transaction():
            mission_status = await conn.fetchval(
                "SELECT status FROM missions WHERE id = $1 FOR NO KEY UPDATE", mission_id
            )
            if mission_status in ("CANCELING", "CANCELED"):
                return False
            sequence = await conn.fetchval(
                """
                UPDATE tasks SET status = $5, assigned_robot_id = NULL, claimed_at = NULL,
                    updated_at = NOW(), params = (params - 'navigation_failure') || $6::jsonb
                WHERE id = $1 AND mission_id = $2 AND assigned_robot_id = $3 AND status = 'FAILED'
                  AND params->'navigation_failure'->>'event_id' = $4
                RETURNING sequence_order
                """,
                failure["task_id"],
                mission_id,
                robot_id,
                failure["event_id"],
                "PENDING" if retry else ("CANCELED" if canceled else "FAILED"),
                {"attempts": failure["attempts"] + 1} if retry else {},
            )
            if sequence is None:
                return False
            if not retry:
                await conn.execute(
                    """
                    UPDATE tasks SET status = 'CANCELED', assigned_robot_id = NULL,
                        claimed_at = NULL, updated_at = NOW()
                    WHERE mission_id = $1 AND sequence_order > $2 AND status = 'PENDING'
                    """,
                    mission_id,
                    sequence,
                )
                await conn.execute(
                    "UPDATE missions SET status = $2, updated_at = NOW() WHERE id = $1",
                    mission_id,
                    "CANCELED" if canceled else "ESCALATED",
                )
            await conn.execute(
                """
                UPDATE robots SET status = CASE WHEN status = 'BUSY' THEN $3 ELSE status END,
                    assigned_mission_id = CASE WHEN assigned_mission_id = $2 THEN NULL ELSE assigned_mission_id END,
                    updated_at = NOW() WHERE id = $1
                """,
                robot_id,
                mission_id,
                "IDLE" if retry or canceled else "MAINTENANCE",
            )
            return True
