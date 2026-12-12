"""A mission's interpretation and plan (split out of MissionModel)."""

from __future__ import annotations

from typing import Any

from .BaseDataModel import BaseDataModel


class MissionPlanModel(BaseDataModel):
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
