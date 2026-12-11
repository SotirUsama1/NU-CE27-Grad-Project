"""Completed loads and unloads, in the order they happened: the input of helpers.live_state (C6 T012b)."""

from __future__ import annotations

from typing import Any

from models.BaseDataModel import BaseDataModel


class BoxMoveModel(BaseDataModel):
    async def list_box_moves(self) -> list[dict[str, Any]]:
        """{robot, primitive_type, target_node, params} of every completed WAIT_FOR_LOAD / WAIT_FOR_UNLOAD."""
        rows = await self._require_pool().fetch(
            """
            SELECT assigned_robot_id AS robot, primitive_type, target_node, params
            FROM tasks
            WHERE status = 'COMPLETED' AND assigned_robot_id IS NOT NULL
              AND primitive_type IN ('WAIT_FOR_LOAD', 'WAIT_FOR_UNLOAD')
            ORDER BY completed_at, created_at, mission_id, sequence_order
            """
        )
        return [dict(row) for row in rows]
