from __future__ import annotations

from typing import Any
from uuid import uuid4

from .BaseDataModel import BaseDataModel

DONE_MISSION_STATES = frozenset({"COMPLETED", "COMPLETED_PARTIAL"})
TERMINAL_MISSION_STATES = DONE_MISSION_STATES | {"CANCELED", "ESCALATED", "REJECTED"}


class MissionModel(BaseDataModel):
    async def create_mission(self, text: str, status: str = "SUBMITTED") -> dict[str, Any]:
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
