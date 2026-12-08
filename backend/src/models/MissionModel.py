from __future__ import annotations

from typing import Any
from uuid import uuid4

from .BaseDataModel import BaseDataModel

TERMINAL_MISSION_STATES = frozenset({"COMPLETED", "CANCELED", "ESCALATED", "REJECTED"})


class MissionModel(BaseDataModel):
    async def create_mission(
        self,
        text: str,
        status: str = "SUBMITTED",
    ) -> dict[str, Any]:
        """Insert a mission record and return it (id, text, status, stamps)."""
        pool = self._require_pool()
        mission_id = str(uuid4())
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO missions (id, text, status)
                VALUES ($1, $2, $3)
                RETURNING id, text, status, created_at, updated_at
                """,
                mission_id,
                text,
                status,
            )
            return dict(row)

    async def create_mission_once(self, text: str, key: str) -> tuple[dict[str, Any], bool]:
        """Return the single mission bound to this submission key."""
        async with self._require_pool().acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                """
                INSERT INTO missions (id, text, idempotency_key) VALUES ($1, $2, $3)
                ON CONFLICT (idempotency_key) DO NOTHING
                RETURNING id, text, status, created_at
                """,
                str(uuid4()),
                text,
                key,
            )
            if row is not None:
                return dict(row), True
            row = await conn.fetchrow(
                "SELECT id, text, status, created_at FROM missions WHERE idempotency_key = $1",
                key,
            )
            return dict(row), False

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

    async def get_mission(self, mission_id: str) -> dict[str, Any] | None:
        """Return one mission record (or ``None`` if unknown)."""
        async with self._require_pool().acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT id, text, status, plan, created_at, updated_at
                FROM missions WHERE id = $1
                """,
                mission_id,
            )
            return dict(row) if row else None

    async def list_recoverable_missions(self, parsed_grace_seconds: float) -> list[dict[str, Any]]:
        """Find missed submissions and parsed missions whose planning may have stalled."""
        async with self._require_pool().acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, text, status, plan, created_at, updated_at
                FROM missions
                WHERE status = 'SUBMITTED'
                   OR (status = 'PARSED' AND plan IS NOT NULL
                       AND updated_at <= NOW() - $1::double precision * INTERVAL '1 second')
                ORDER BY created_at ASC
                """,
                parsed_grace_seconds,
            )
            return [dict(r) for r in rows]

    async def record_mission_interpretation(
        self, mission_id: str, plan: dict[str, Any] | None, *, rejected: bool = False
    ) -> bool:
        """Persist the first interpretation or rejection details for a submission."""
        async with self._require_pool().acquire() as conn:
            row = await conn.fetchval(
                """
                UPDATE missions SET plan = $2, status = $3, updated_at = NOW()
                WHERE id = $1 AND status = 'SUBMITTED'
                RETURNING id
                """,
                mission_id,
                plan,
                "REJECTED" if rejected or plan is None else "PARSED",
            )
            return row is not None

    async def update_mission_status(self, mission_id: str, status: str) -> None:
        """Transition a mission's status (SUBMITTED, PARSED, PLANNED, ...)."""
        async with self._require_pool().acquire() as conn:
            await conn.execute(
                """
                UPDATE missions SET status = $2, updated_at = NOW() WHERE id = $1
                  AND status NOT IN ('CANCELING', 'CANCELED')
                """,
                mission_id,
                status,
            )

    async def complete_mission_if_finished(self, mission_id: str) -> None:
        """Close an active mission once every task is complete or canceled."""
        async with self._require_pool().acquire() as conn:
            await conn.execute(
                """
                UPDATE missions m SET status = 'COMPLETED', updated_at = NOW()
                WHERE m.id = $1
                  AND m.status NOT IN ('COMPLETED', 'REJECTED', 'CANCELING', 'CANCELED', 'ESCALATED')
                  AND EXISTS (
                      SELECT 1 FROM tasks t WHERE t.mission_id = m.id AND t.status = 'COMPLETED'
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM tasks t
                      WHERE t.mission_id = m.id AND t.status NOT IN ('COMPLETED', 'CANCELED')
                        AND NOT (
                            t.status = 'FAILED'
                            AND NOT COALESCE(t.params ? 'navigation_failure', false)
                            AND EXISTS (
                                SELECT 1
                                FROM jsonb_array_elements(COALESCE(
                                    m.plan->'supervisory_history', '[]'::jsonb
                                )) AS recovery
                                WHERE recovery->>'task_id' = t.id
                                  AND recovery->>'decision' = 'PATCH_DAG'
                            )
                        )
                  )
                """,
                mission_id,
            )

    async def set_mission_plan(self, mission_id: str, plan: dict[str, Any]) -> None:
        """Persist the interpreted (grounded) mission intent for later replans."""
        async with self._require_pool().acquire() as conn:
            await conn.execute(
                "UPDATE missions SET plan = $2, updated_at = NOW() WHERE id = $1",
                mission_id,
                plan,
            )

    async def get_mission_plan(self, mission_id: str) -> dict[str, Any] | None:
        """Return the persisted mission intent (or ``None`` when unparsed)."""
        async with self._require_pool().acquire() as conn:
            return await conn.fetchval("SELECT plan FROM missions WHERE id = $1", mission_id)
