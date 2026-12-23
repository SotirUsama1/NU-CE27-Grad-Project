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

    async def claimed_steps(self) -> dict[str, str]:
        """robot -> "<step> to <node>" of its claimed task (tasks/situation.py: what the robot is doing)."""
        rows = await self._require_pool().fetch(
            """
            SELECT assigned_robot_id AS robot,
                   COALESCE(step_key, primitive_type) || ' to ' || COALESCE(target_node, '?') AS step
            FROM tasks WHERE status = 'CLAIMED' AND assigned_robot_id IS NOT NULL
            """
        )
        return {row["robot"]: row["step"] for row in rows}

    async def queued_targets(self, robot: str) -> list[str]:
        """Goals of the waiting drives in the groups this robot holds (tasks/parking.py: work still to come)."""
        rows = await self._require_pool().fetch(
            """
            SELECT DISTINCT t.target_node FROM tasks t JOIN missions m ON m.id = t.mission_id
            WHERE t.status = 'PENDING' AND t.primitive_type = 'NAVIGATE_TO' AND t.affinity_group IS NOT NULL
              AND m.status NOT IN ('COMPLETED', 'REJECTED', 'CANCELING', 'CANCELED', 'ESCALATED')
              AND EXISTS (SELECT 1 FROM tasks o WHERE o.mission_id = t.mission_id
                          AND o.affinity_group = t.affinity_group AND o.assigned_robot_id = $1)
            """,
            robot,
        )
        return [row["target_node"] for row in rows]

    async def clear_way_requests(self) -> list[str]:
        """Robots a supervisor's CLEAR_WAY named for a step that still waits (tasks/parking.py moves them)."""
        rows = await self._require_pool().fetch(
            "SELECT DISTINCT params->>'clear_way' AS robot FROM tasks "
            "WHERE status = 'PENDING' AND params ? 'clear_way'"
        )
        return [row["robot"] for row in rows]

    async def clear_way_for(self) -> dict[str, str]:
        """Robot a CLEAR_WAY named -> the robot whose step waits for it (params.clear_for, clear_way.py)."""
        rows = await self._require_pool().fetch(
            "SELECT DISTINCT params->>'clear_way' AS robot, params->>'clear_for' AS stuck FROM tasks "
            "WHERE status = 'PENDING' AND params ? 'clear_way' AND params ? 'clear_for'"
        )
        return {row["robot"]: row["stuck"] for row in rows}
