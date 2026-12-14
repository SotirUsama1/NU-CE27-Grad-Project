"""What an ESCALATE or a cancel of a failed task stops (docs/plans/PLAN.md #14, split out of task_failures.py).

A step plan (tasks with step keys): only the failed task's affinity group (its box or inspection) and the steps
that wait on its unfinished steps, directly or not. The rest of the mission goes on; the failed task is marked
``escalated`` and the mission ends ESCALATED when nothing else is left (mission_completion.py), at once if
nothing is. S9b 2026-12-14: jackal1's escalation stopped husky1, which held D-006 for the dock.
A rule-path mission (no step keys), and a cancel: every later step is canceled and the mission closes, as before.
"""

from __future__ import annotations

import json
from typing import Any


def _depends(row: dict[str, Any]) -> list[str]:
    deps = row.get("depends_on") or []
    return json.loads(deps) if isinstance(deps, str) else list(deps)


def stopped_task_ids(rows: list[dict[str, Any]], failed: dict[str, Any]) -> set[str]:
    group = failed["affinity_group"]
    keys = {failed["step_key"]} | {
        row["step_key"]
        for row in rows
        if group is not None and row["affinity_group"] == group and row["status"] != "COMPLETED"
    }
    grown = True
    while grown:
        grown = False
        for row in rows:
            if row["step_key"] not in keys and set(_depends(row)) & keys:
                keys.add(row["step_key"])
                grown = True
    return {row["id"] for row in rows if row["step_key"] in keys}


async def close_after_failure(conn, mission_id: str, task_id: str, sequence: int, canceled: bool):
    rows = [
        dict(row)
        for row in await conn.fetch(
            "SELECT id, step_key, affinity_group, depends_on, status FROM tasks WHERE mission_id = $1",
            mission_id,
        )
    ]
    failed = next(row for row in rows if row["id"] == task_id)
    if not canceled and failed["step_key"]:
        stopped = stopped_task_ids(rows, failed)
        await conn.execute(
            """UPDATE tasks SET status = 'CANCELED', assigned_robot_id = NULL, claimed_at = NULL,
                updated_at = NOW() WHERE id = ANY($1::text[]) AND status = 'PENDING'""",
            sorted(stopped),
        )
        await conn.execute(
            """UPDATE tasks SET params = COALESCE(params, '{}'::jsonb)
                || jsonb_build_object('escalated', true) WHERE id = $1""",
            task_id,
        )
        if any(r["status"] in ("PENDING", "CLAIMED") and r["id"] not in stopped for r in rows):
            return  # the rest goes on
    else:
        await conn.execute(
            """UPDATE tasks SET status = 'CANCELED', assigned_robot_id = NULL, claimed_at = NULL,
                updated_at = NOW() WHERE mission_id = $1 AND sequence_order > $2 AND status = 'PENDING'""",
            mission_id,
            sequence,
        )
    await conn.execute(
        "UPDATE missions SET status = $2, updated_at = NOW() WHERE id = $1",
        mission_id,
        "CANCELED" if canceled else "ESCALATED",
    )
