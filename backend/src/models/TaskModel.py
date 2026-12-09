from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

from .BaseDataModel import BaseDataModel

# Whether robot ``r`` may run task ``t``: the claim query's robot predicate, one rule with the validator's
# ``robot_meets_requirements`` (regression_tests/test_box_requirements.py checks they agree). A shelf key binds
# a robot only when its specs state that limit (generic profiles do not); a malformed limit fails closed.
ROBOT_ELIGIBLE_SQL = """
    (t.required_capability IS NULL OR r.capabilities ? t.required_capability)
    AND (t.primitive_type <> 'INSPECT_ZONE' OR r.capabilities ? 'INSPECT')
    AND (NOT COALESCE(t.params ? 'required_capabilities', false)
         OR (jsonb_typeof(t.params->'required_capabilities') = 'array'
             AND r.capabilities @> (t.params->'required_capabilities')))
    AND (NOT COALESCE(t.params ? 'min_payload_kg', false)
         OR CASE WHEN jsonb_typeof(t.params->'min_payload_kg') = 'number'
              THEN (t.params->>'min_payload_kg')::numeric >= 0 AND
                   COALESCE(
                       CASE WHEN jsonb_typeof(r.specs->'max_payload_kg') = 'number'
                            THEN (r.specs->>'max_payload_kg')::numeric END, 0
                   ) >= (t.params->>'min_payload_kg')::numeric
              ELSE false END)
    AND (NOT COALESCE(t.params ? 'required_shape', false)
         OR (jsonb_typeof(t.params->'required_shape') = 'string'
             AND jsonb_typeof(r.specs->'supported_shapes') = 'array'
             AND (r.specs->'supported_shapes') ? (t.params->>'required_shape')))
    AND (NOT COALESCE(t.params ? 'required_shelf_levels', false)
         OR NOT COALESCE(r.specs ? 'shelf_levels', false)
         OR (jsonb_typeof(t.params->'required_shelf_levels') = 'array'
             AND jsonb_typeof(r.specs->'shelf_levels') = 'array'
             AND (r.specs->'shelf_levels') @> (t.params->'required_shelf_levels')))
    AND (NOT COALESCE(t.params ? 'shelf_box_depth_m', false)
         OR NOT COALESCE(r.specs ? 'max_shelf_box_m', false)
         OR (jsonb_typeof(t.params->'shelf_box_depth_m') = 'number'
             AND jsonb_typeof(r.specs->'max_shelf_box_m'->'depth') = 'number'
             AND (r.specs->'max_shelf_box_m'->>'depth')::numeric
                 >= (t.params->>'shelf_box_depth_m')::numeric))
    AND (NOT COALESCE(t.params ? 'shelf_box_width_m', false)
         OR NOT COALESCE(r.specs ? 'max_shelf_box_m', false)
         OR (jsonb_typeof(t.params->'shelf_box_width_m') = 'number'
             AND jsonb_typeof(r.specs->'max_shelf_box_m'->'width') = 'number'
             AND (r.specs->'max_shelf_box_m'->>'width')::numeric
                 >= (t.params->>'shelf_box_width_m')::numeric))
"""


class _StalePatch(Exception):
    """A row the validated patch re-derived changed before the patch could commit."""


class TaskModel(BaseDataModel):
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
                """
                SELECT t.id, t.mission_id, t.sequence_order, t.step_key, t.depends_on,
                       t.required_capability, t.affinity_group,
                       t.primitive_type, t.target_node, t.params
                FROM tasks t JOIN missions m ON m.id = t.mission_id
                WHERE t.status = 'PENDING'
                  AND t.assigned_robot_id IS NULL
                  AND NOT (t.id = ANY($2::text[]))
                  AND m.status NOT IN ('COMPLETED', 'REJECTED', 'CANCELING', 'CANCELED', 'ESCALATED')
                  AND EXISTS (
                      SELECT 1 FROM robots r WHERE r.id = $1 AND """
                + ROBOT_ELIGIBLE_SQL
                + """
                  )
                  AND (
                      (t.step_key IS NULL AND (
                          t.sequence_order = 1
                          OR EXISTS (
                              SELECT 1 FROM tasks t2
                              WHERE t2.mission_id = t.mission_id
                                AND t2.sequence_order = t.sequence_order - 1
                                AND t2.status = 'COMPLETED'
                                AND t2.assigned_robot_id = $1
                          )
                      ))
                      OR (t.step_key IS NOT NULL
                          AND NOT EXISTS (
                              SELECT 1 FROM jsonb_array_elements_text(t.depends_on) AS dep(key)
                              WHERE NOT EXISTS (
                                  SELECT 1 FROM tasks td
                                  WHERE td.mission_id = t.mission_id AND td.step_key = dep.key
                                    AND td.status = 'COMPLETED'
                              )
                          )
                          AND (t.affinity_group IS NULL OR NOT EXISTS (
                              SELECT 1 FROM tasks ta
                              WHERE ta.mission_id = t.mission_id AND ta.affinity_group = t.affinity_group
                                AND ta.status IN ('CLAIMED', 'COMPLETED')
                                AND ta.assigned_robot_id IS DISTINCT FROM $1
                          ))
                      )
                  )
                ORDER BY t.created_at ASC, t.sequence_order ASC
                FOR UPDATE OF t SKIP LOCKED
                FOR SHARE OF m SKIP LOCKED
                LIMIT 1
                """,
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
                """
                SELECT pg_try_advisory_xact_lock(
                    hashtextextended(jsonb_build_array($1::text, $2::text)::text, 0)
                )
                """,
                row["mission_id"],
                row["affinity_group"],
            )
            if not group_locked:
                excluded.append(row["id"])
                continue
            # Read after taking the group lock so a just-committed claim is visible.
            conflict = await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM tasks
                    WHERE mission_id = $1 AND affinity_group = $2
                      AND status IN ('CLAIMED', 'COMPLETED')
                      AND assigned_robot_id IS DISTINCT FROM $3
                )
                """,
                row["mission_id"],
                row["affinity_group"],
                robot_id,
            )
            if not conflict:
                break
            excluded.append(row["id"])

        await conn.execute(
            """
                UPDATE tasks
                SET status = 'CLAIMED',
                    assigned_robot_id = $1,
                    claimed_at = NOW(),
                    updated_at = NOW()
                WHERE id = $2
                """,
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

    async def list_mission_tasks(self, mission_id: str) -> list[dict[str, Any]]:
        """Return every task of a mission, ordered by sequence_order."""
        async with self._require_pool().acquire() as conn:
            return [dict(row) for row in await self._fetch_mission_tasks(conn, mission_id)]

    @staticmethod
    async def _fetch_mission_tasks(conn, mission_id: str):
        return await conn.fetch(
            """
            SELECT id, mission_id, sequence_order, status, primitive_type, target_node,
                   params - 'navigation_failure' AS params, step_key, depends_on,
                   required_capability, affinity_group, assigned_robot_id, claimed_at, completed_at
            FROM tasks WHERE mission_id = $1
            ORDER BY sequence_order
            """,
            mission_id,
        )

    async def get_task(self, task_id: str) -> dict[str, Any] | None:
        """Return one task row (or ``None`` if unknown)."""
        async with self._require_pool().acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT id, mission_id, sequence_order, status, primitive_type,
                       target_node, params, step_key, depends_on, required_capability,
                       affinity_group, assigned_robot_id, claimed_at, completed_at
                FROM tasks WHERE id = $1
                """,
                task_id,
            )
            return dict(row) if row else None

    async def delete_tasks_from(self, mission_id: str, sequence_order: int) -> int:
        """Delete a mission's non-COMPLETED tasks from ``sequence_order`` on.

        Used by the supervisory REPLAN path: the failed task and any stale
        pending tail are replaced by a fresh sequence reusing those order
        numbers (COMPLETED tasks are kept for the claim-gating prefix).
        """
        async with self._require_pool().acquire() as conn:
            result = await conn.execute(
                """
                DELETE FROM tasks
                WHERE mission_id = $1 AND sequence_order >= $2
                  AND status <> 'COMPLETED'
                """,
                mission_id,
                int(sequence_order),
            )
            return int(result.split()[-1])

    async def increment_task_attempts(self, task_id: str) -> int:
        """Bump ``params.attempts`` and return the new count (0 if no task)."""
        async with self._require_pool().acquire() as conn:
            attempts = await conn.fetchval(
                """
                UPDATE tasks
                SET params = COALESCE(params, '{}'::jsonb)
                               || jsonb_build_object(
                                    'attempts',
                                    COALESCE((params->>'attempts')::int, 0) + 1),
                    updated_at = NOW()
                WHERE id = $1
                RETURNING (params->>'attempts')::int
                """,
                task_id,
            )
            return int(attempts or 0)
