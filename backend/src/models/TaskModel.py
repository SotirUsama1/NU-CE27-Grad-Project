from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

from .claim_sql import CLAIM_SQL, CLAIM_UPDATE_SQL, CONFLICT_SQL, LOCK_SQL
from .task_queries import TaskQueryModel


class _StalePatch(Exception):
    """A row the validated patch re-derived changed before the patch could commit."""


class TaskModel(TaskQueryModel):
    async def claim_next_task(
        self,
        robot_id: str,
        excluded_task_ids: list[str] | None = None,
    ) -> dict[str, Any] | None:
        """Atomically claim the next claimable task for ``robot_id``.

        Legacy tasks wait for the previous step to complete on the same robot.
        DAG tasks wait for all named prerequisites and use group-scoped affinity.

        Candidates are dispatched FIFO by ``created_at`` (oldest mission
        first), then by ``sequence_order``.

        On success the task is marked ``CLAIMED`` and pinned to
        ``assigned_robot_id`` (robot session affinity).
        """
        async with self._require_pool().acquire() as conn, conn.transaction():
            return await self._claim_candidate(conn, robot_id, excluded_task_ids)

    @staticmethod
    async def _claim_candidate(conn, robot_id: str, excluded_task_ids: list[str] | None):
        excluded = list(excluded_task_ids or [])
        while True:
            row = await conn.fetchrow(
                CLAIM_SQL,
                robot_id,
                excluded,
            )
            if row is None:
                return None

            # Claims share the mission lock with other claims and exclude
            # mission state changes. Serialize robot affinity within each group.
            if row.get("step_key") is None or row.get("affinity_group") is None:
                break
            group_locked = await conn.fetchval(
                LOCK_SQL,
                row["mission_id"],
                row["affinity_group"],
            )
            if not group_locked:
                excluded.append(row["id"])
                continue
            # Read after taking the group lock so a just-committed claim is visible.
            conflict = await conn.fetchval(
                CONFLICT_SQL,
                row["mission_id"],
                row["affinity_group"],
                robot_id,
            )
            if not conflict:
                break
            excluded.append(row["id"])

        await conn.execute(
            CLAIM_UPDATE_SQL,
            robot_id,
            row["id"],
        )
        return dict(row)

    @asynccontextmanager
    async def replace_blocked_task(
        self, robot_id: str, task: dict, excluded: list[str]
    ) -> AsyncIterator[tuple[dict | None, bool]]:
        """Hand a stationary robot to the next candidate in one durable commit."""
        async with self._require_pool().acquire() as conn, conn.transaction():
            status = await conn.fetchval(
                "SELECT status FROM missions WHERE id = $1 FOR NO KEY UPDATE", task["mission_id"]
            )
            if status in ("CANCELING", "CANCELED"):
                yield None, False
                return
            released = await conn.fetchval(
                """UPDATE tasks SET status='PENDING', assigned_robot_id=NULL, claimed_at=NULL,
                       updated_at=NOW() WHERE id=$1 AND status='CLAIMED' AND assigned_robot_id=$2
                       RETURNING TRUE""",
                task["id"],
                robot_id,
            )
            if (
                not released
                or await conn.fetchval("SELECT status FROM robots WHERE id=$1 FOR UPDATE", robot_id)
                != "BUSY"
            ):
                yield None, False
                return
            replacement = await self._claim_candidate(conn, robot_id, excluded)
            if replacement is not None:
                yield replacement, False
                return
            await conn.execute(
                "UPDATE robots SET status='IDLE', updated_at=NOW() WHERE id=$1", robot_id
            )
            yield None, True

    async def update_task_status(
        self,
        task_id: str,
        status: str,
        robot_id: str | None = None,
    ) -> None:
        """Transition ``task_id`` to ``status``.

        * ``COMPLETED`` enforces robot session affinity: only the claiming
          robot may complete its own task.
        * ``PENDING`` is a full reset (unclaim): the robot pin, claim stamp,
          and completion stamp are cleared, otherwise the task would remain
          invisible to the claim query (``assigned_robot_id IS NULL``) and
          become permanently unclaimable.
        """
        if status == "COMPLETED":
            await self.complete_task_with_params(task_id, robot_id, {})
            return
        async with self._require_pool().acquire() as conn:
            if status == "PENDING":
                await conn.execute(
                    """
                    UPDATE tasks
                    SET status = $1,
                        assigned_robot_id = NULL,
                        claimed_at = NULL,
                        completed_at = NULL,
                        updated_at = NOW()
                    WHERE id = $2 AND status <> 'CANCELED'
                    """,
                    status,
                    task_id,
                )
            else:
                await conn.execute(
                    """
                    UPDATE tasks
                    SET status = $1,
                        updated_at = NOW()
                    WHERE id = $2
                    """,
                    status,
                    task_id,
                )

    async def complete_task_with_params(
        self, task_id: str, robot_id: str | None, extra_params: dict[str, Any]
    ) -> None:
        """Complete a robot's claimed task and merge its verification metadata."""
        async with self._require_pool().acquire() as conn:
            await conn.execute(
                """
                UPDATE tasks
                SET status = $1,
                    params = COALESCE(params, '{}'::jsonb) || $4::jsonb,
                    completed_at = NOW(),
                    updated_at = NOW()
                WHERE id = $2 AND assigned_robot_id = $3 AND status = 'CLAIMED'
                """,
                "COMPLETED",
                task_id,
                robot_id,
                extra_params,
            )

    async def unclaim_task(self, task_id: str) -> None:
        """Release ``task_id`` back to the dispatchable pool.

        Resets the task to ``PENDING`` and clears ``assigned_robot_id`` (and
        the claim/completion stamps) so it becomes claimable again by any
        robot. Used when segment locks cannot be acquired or on retry.
        """
        await self.update_task_status(task_id, "PENDING")

    async def create_task(
        self,
        mission_id: str,
        sequence_order: int,
        primitive_type: str,
        target_node: str | None = None,
        params: dict[str, Any] | None = None,
        *,
        step_key: str | None = None,
        depends_on: list[str] | None = None,
        required_capability: str | None = None,
        affinity_group: str | None = None,
    ) -> dict[str, Any]:
        """Insert one PENDING primitive task and return the row."""
        async with self._require_pool().acquire() as conn:
            return await self._insert_task(
                conn,
                mission_id,
                {
                    "sequence_order": sequence_order,
                    "primitive_type": primitive_type,
                    "target_node": target_node,
                    "params": params,
                    "step_key": step_key,
                    "depends_on": depends_on,
                    "required_capability": required_capability,
                    "affinity_group": affinity_group,
                },
            )

    @staticmethod
    async def _insert_task(conn, mission_id: str, task: dict[str, Any]) -> dict[str, Any]:
        row = await conn.fetchrow(
            """
            INSERT INTO tasks
                (id, mission_id, sequence_order, status, primitive_type, target_node,
                 params, step_key, depends_on, required_capability, affinity_group)
            VALUES ($1, $2, $3, 'PENDING', $4, $5, $6, $7, $8, $9, $10)
            RETURNING id, mission_id, sequence_order, status, primitive_type, target_node,
                      params, step_key, depends_on, required_capability, affinity_group
            """,
            str(uuid4()),
            mission_id,
            int(task["sequence_order"]),
            task["primitive_type"],
            task.get("target_node"),
            task.get("params") or {},
            task.get("step_key"),
            task.get("depends_on") or [],
            task.get("required_capability"),
            task.get("affinity_group"),
        )
        return dict(row)

    async def apply_dag_patch(
        self,
        mission_id: str,
        failure: dict[str, Any],
        cancel_step_keys: list[str],
        new_steps: list[dict[str, Any]],
        retire_robot: bool = False,
        *,
        expected_tasks: dict[str, str] | None = None,
        update_params: list[dict[str, Any]] | None = None,
        reason: str = "",
    ) -> list[dict[str, Any]]:
        """Commit a validated replacement for the current failure event exactly once.

        ``update_params`` ({task_id, status, robot_id, expected, params}) are the PENDING or CLAIMED rows whose
        requirements the validated DAG re-derived (dag_recovery.validate_patch). Each is rewritten in this
        transaction only while its status, assigned robot and params are still the validated ones; otherwise
        nothing of the patch is committed."""
        try:
            return await self._apply_dag_patch(
                mission_id,
                failure,
                cancel_step_keys,
                new_steps,
                retire_robot,
                expected_tasks,
                update_params or [],
                reason,
            )
        except _StalePatch:
            return []

    async def _apply_dag_patch(
        self,
        mission_id: str,
        failure: dict[str, Any],
        cancel_step_keys: list[str],
        new_steps: list[dict[str, Any]],
        retire_robot: bool,
        expected_tasks: dict[str, str] | None,
        update_params: list[dict[str, Any]],
        reason: str,
    ) -> list[dict[str, Any]]:
        async with self._require_pool().acquire() as conn, conn.transaction():
            mission = await conn.fetchrow(
                "SELECT status, plan FROM missions WHERE id = $1 FOR NO KEY UPDATE", mission_id
            )
            if not mission or mission["status"] not in ("PLANNED", "EXECUTING"):
                return []
            locked = await conn.fetch(
                """
                SELECT id, step_key, status, assigned_robot_id, sequence_order, params
                FROM tasks WHERE mission_id = $1 ORDER BY sequence_order FOR UPDATE
                """,
                mission_id,
            )
            if expected_tasks is not None and expected_tasks != {
                row["id"]: row["status"] for row in locked
            }:
                return []

            failed = next((row for row in locked if row["id"] == failure["task_id"]), None)
            if (
                failed is None
                or failed["status"] != "FAILED"
                or failed["assigned_robot_id"] != failure["robot_id"]
            ):
                return []
            active_event = (failed["params"] or {}).get("navigation_failure") or {}
            if active_event.get("event_id") != failure["event_id"]:
                return []
            pending_keys = {row["step_key"] for row in locked if row["status"] == "PENDING"}
            if not set(cancel_step_keys) <= pending_keys or not new_steps:
                return []

            # The rows are locked (FOR UPDATE above), so no claim can take them before this commits.
            for change in update_params:
                updated = await conn.fetchval(
                    """
                    UPDATE tasks SET params = $3::jsonb, updated_at = NOW()
                    WHERE id = $1 AND mission_id = $4 AND status = $5
                      AND assigned_robot_id IS NOT DISTINCT FROM $6 AND params = $2::jsonb
                    RETURNING TRUE
                    """,
                    change["task_id"],
                    change["expected"],
                    change["params"],
                    mission_id,
                    change.get("status", "PENDING"),
                    change.get("robot_id"),
                )
                if not updated:
                    raise _StalePatch  # rolls back the whole patch

            await conn.execute(
                "UPDATE tasks SET params = params - 'navigation_failure', updated_at = NOW() "
                "WHERE id = $1",
                failed["id"],
            )
            await conn.execute(
                """
                UPDATE tasks SET status = 'CANCELED', updated_at = NOW()
                WHERE mission_id = $1 AND step_key = ANY($2::text[]) AND status = 'PENDING'
                """,
                mission_id,
                cancel_step_keys,
            )
            entry_sequence = max(row["sequence_order"] for row in locked) + 1
            added_keys = {step["step_key"] for step in new_steps}
            inserted = []
            for order, step in enumerate(new_steps, entry_sequence):
                params = dict(step.get("params") or {})
                if not added_keys.intersection(step.get("depends_on") or []):
                    params["attempts"] = int(active_event.get("attempts") or 0) + 1
                inserted.append(
                    await self._insert_task(
                        conn, mission_id, {**step, "sequence_order": order, "params": params}
                    )
                )

            record = {
                **active_event,
                "step_key": failed["step_key"],
                "decision": "PATCH_DAG",
                "decision_reason": reason,
                "cancel_step_keys": cancel_step_keys,
                "add_step_keys": [step["step_key"] for step in new_steps],
                "updated_task_ids": [change["task_id"] for change in update_params],
                "retire_robot_to_maintenance": retire_robot,
            }
            plan = dict(mission["plan"] or {})
            plan["supervisory_history"] = [*(plan.get("supervisory_history") or []), record]
            await conn.execute(
                "UPDATE missions SET status = 'PLANNED', plan = $2, updated_at = NOW() WHERE id = $1",
                mission_id,
                plan,
            )
            await conn.execute(
                """
                UPDATE robots SET status = $2, updated_at = NOW()
                WHERE id = $1 AND (status = 'BUSY' OR $2 = 'MAINTENANCE')
                """,
                failure["robot_id"],
                "MAINTENANCE" if retire_robot else "IDLE",
            )
            return inserted

    async def create_tasks_batch(
        self,
        mission_id: str,
        tasks: list[dict[str, Any]],
        mission_status: str | None = None,
        delete_from_sequence_order: int | None = None,
        failure: dict[str, Any] | None = None,
        *,
        from_parsed: bool = False,
    ) -> list[dict[str, Any]]:
        """Atomically persist multiple primitive tasks within a transaction.

        If ``delete_from_sequence_order`` is provided, any non-COMPLETED tasks
        for ``mission_id`` with ``sequence_order >= delete_from_sequence_order``
        are deleted within the transaction before inserting the new tasks.
        If ``mission_status`` is provided, the mission record is updated.
        Fresh planning uses ``from_parsed`` to claim the mission for the duration
        of this transaction and recover any tasks already committed by an older worker.
        """
        pool = self._require_pool()
        rows: list[dict[str, Any]] = []
        async with pool.acquire() as conn, conn.transaction():
            if from_parsed:
                claimed = await conn.fetchval(
                    """
                    SELECT id FROM missions
                    WHERE id = $1 AND status = 'PARSED'
                    FOR NO KEY UPDATE
                    """,
                    mission_id,
                )
                if claimed is None:
                    return []
                existing = await self._fetch_mission_tasks(conn, mission_id)
                if existing:
                    rows = [dict(row) for row in existing]
                    tasks = []
                mission_status = (
                    "COMPLETED"
                    if any(row["status"] == "COMPLETED" for row in rows)
                    and all(row["status"] in ("COMPLETED", "CANCELED") for row in rows)
                    else "PLANNED"
                )
            if failure is not None:
                status = await conn.fetchval(
                    "SELECT status FROM missions WHERE id = $1 FOR NO KEY UPDATE", mission_id
                )
                if status in ("CANCELING", "CANCELED"):
                    return []
                sequence = await conn.fetchval(
                    """
                    SELECT sequence_order FROM tasks
                    WHERE id = $1 AND mission_id = $2 AND assigned_robot_id = $3 AND status = 'FAILED'
                      AND params->'navigation_failure'->>'event_id' = $4 FOR UPDATE
                    """,
                    failure["task_id"],
                    mission_id,
                    failure["robot_id"],
                    failure["event_id"],
                )
                if sequence is None or sequence != delete_from_sequence_order:
                    return []
            if delete_from_sequence_order is not None:
                await conn.execute(
                    """
                    DELETE FROM tasks
                    WHERE mission_id = $1 AND sequence_order >= $2
                      AND status <> 'COMPLETED'
                    """,
                    mission_id,
                    int(delete_from_sequence_order),
                )
            for t in tasks:
                rows.append(await self._insert_task(conn, mission_id, t))
            if mission_status:
                await conn.execute(
                    "UPDATE missions SET status = $2, updated_at = NOW() WHERE id = $1",
                    mission_id,
                    mission_status,
                )
            if failure is not None:
                await conn.execute(
                    "UPDATE robots SET status = 'IDLE', updated_at = NOW() WHERE id = $1 AND status = 'BUSY'",
                    failure["robot_id"],
                )
        return rows
