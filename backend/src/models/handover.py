"""Apply a supervisor's HANDOVER (stores/agents/handover.py) in one transaction, as apply_dag_patch applies a patch:
the failed row and the cancelled unload get their ``~handed`` keys, so the new steps can take the old ones (a key
is unique within a mission, cancelled rows too), the unload is cancelled, the new steps are added, the mission is
PLANNED again and the robot IDLE. The record in plan.supervisory_history says PATCH_DAG with ``handover``, so the
failed row no longer holds the mission open (mission_completion.py)."""

from __future__ import annotations

from typing import Any

from models.BaseDataModel import BaseDataModel


class HandoverModel(BaseDataModel):
    async def apply_handover(
        self,
        mission_id: str,
        failure: dict[str, Any],
        renames: dict[str, str],
        cancel_ids: list[str],
        new_steps: list[dict[str, Any]],
        expected_tasks: dict[str, str],
        reason: str = "",
    ) -> list[dict[str, Any]]:
        """The inserted rows; [] (nothing changed) when the mission, the failure or a task moved on meanwhile."""
        async with self._require_pool().acquire() as conn, conn.transaction():
            mission = await conn.fetchrow(
                "SELECT status, plan FROM missions WHERE id = $1 FOR NO KEY UPDATE", mission_id
            )
            if not mission or mission["status"] not in ("PLANNED", "EXECUTING"):
                return []
            locked = await conn.fetch(
                "SELECT id, step_key, status, assigned_robot_id, sequence_order, params FROM tasks "
                "WHERE mission_id = $1 ORDER BY sequence_order FOR UPDATE",
                mission_id,
            )
            if expected_tasks != {row["id"]: row["status"] for row in locked}:
                return []
            failed = next((row for row in locked if row["id"] == failure["task_id"]), None)
            event = ((failed["params"] or {}).get("navigation_failure") or {}) if failed else {}
            if (
                failed is None
                or failed["status"] != "FAILED"
                or failed["assigned_robot_id"] != failure["robot_id"]
                or event.get("event_id") != failure["event_id"]
            ):
                return []
            await conn.execute(
                "UPDATE tasks SET params = params - 'navigation_failure', updated_at = NOW() WHERE id = $1",
                failed["id"],
            )
            await conn.execute(
                "UPDATE tasks SET status = 'CANCELED', updated_at = NOW() "
                "WHERE id = ANY($1::text[]) AND status = 'PENDING'",
                cancel_ids,
            )
            for old, new in renames.items():
                await conn.execute(
                    "UPDATE tasks SET step_key = $3, updated_at = NOW() WHERE mission_id = $1 AND step_key = $2",
                    mission_id,
                    old,
                    new,
                )
            order = max(row["sequence_order"] for row in locked) + 1
            inserted = []
            for offset, step in enumerate(new_steps):
                params = dict(step.get("params") or {})
                if offset == 0:  # the first new step carries the failed step's attempts on
                    params["attempts"] = int(event.get("attempts") or 0) + 1
                task = {**step, "sequence_order": order + offset, "params": params}
                inserted.append(await self._insert_task(conn, mission_id, task))
            record = {
                **event,
                "task_id": failed["id"],
                "step_key": failed["step_key"],
                "decision": "PATCH_DAG",
                "decision_reason": reason,
                "handover": {
                    "renames": renames,
                    "add_step_keys": [s["step_key"] for s in new_steps],
                },
            }
            plan = dict(mission["plan"] or {})
            plan["supervisory_history"] = [*(plan.get("supervisory_history") or []), record]
            await conn.execute(
                "UPDATE missions SET status = 'PLANNED', plan = $2, updated_at = NOW() WHERE id = $1",
                mission_id,
                plan,
            )
            await conn.execute(
                "UPDATE robots SET status = 'IDLE', updated_at = NOW() WHERE id = $1 AND status = 'BUSY'",
                failure["robot_id"],
            )
            return inserted
