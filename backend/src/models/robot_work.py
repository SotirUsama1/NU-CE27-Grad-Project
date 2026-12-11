"""What each robot is doing now: its claimed tasks and their missions (C6 US9 AC2, T012c)."""

from __future__ import annotations

from typing import Any

from models.BaseDataModel import BaseDataModel


class RobotWorkModel(BaseDataModel):
    async def list_robot_work(self) -> list[dict[str, Any]]:
        """{robot, mission_id, mission_text, target_node} of every claimed task, by robot then claim time."""
        rows = await self._require_pool().fetch(
            """
            SELECT t.assigned_robot_id AS robot, t.mission_id, m.text AS mission_text, t.target_node
            FROM tasks t JOIN missions m ON m.id = t.mission_id
            WHERE t.status = 'CLAIMED' AND t.assigned_robot_id IS NOT NULL
            ORDER BY t.assigned_robot_id, t.claimed_at
            """
        )
        return [dict(row) for row in rows]
