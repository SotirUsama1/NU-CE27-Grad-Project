"""Persist DAG tasks or sequence legacy mission intents into primitives.

Maps a grounded intent into the strict primitive sequence

    NAVIGATE_TO -> WAIT_FOR_LOAD -> NAVIGATE_TO -> WAIT_FOR_UNLOAD ->
    REPORT_STATUS

(when the mission transports an item; plain missions skip the load/unload
pair) and persists it to PostgreSQL via ``db.py``. It also serves the
supervisory REPLAN path: it rebuilds the remaining sequence from the failed
task's position so the claim-gating prefix (preceding COMPLETED task) stays
intact, and wakes the dispatcher on ``cyberscape:mission:new``.
"""

from __future__ import annotations

import logging

from helpers.box_catalog import derive_requirements
from stores.agents.state import Decision, WorkflowState

logger = logging.getLogger(__name__)


def plan_steps(intent: dict) -> list[dict]:
    """Canonical primitive steps for one grounded intent."""
    item = intent.get("item")
    source_node = intent.get("source_node")
    destination_node = intent.get("destination_node")
    is_transport = (intent.get("mission_type") == "TRANSPORT") or bool(item)
    steps: list[dict] = []
    if source_node:
        steps.append(
            {
                "primitive_type": "NAVIGATE_TO",
                "target_node": source_node,
                "params": {"purpose": "PICK_UP"},
            }
        )
    if is_transport and source_node:
        steps.append(
            {
                "primitive_type": "WAIT_FOR_LOAD",
                "target_node": source_node,
                "params": {"item": item} if item else {"cargo": "unspecified"},
            }
        )
    steps.append(
        {
            "primitive_type": "NAVIGATE_TO",
            "target_node": destination_node,
            "params": {"purpose": "DELIVER" if is_transport else "NAVIGATE"},
        }
    )
    if is_transport:
        steps.append(
            {
                "primitive_type": "WAIT_FOR_UNLOAD",
                "target_node": destination_node,
                "params": {"item": item} if item else {"cargo": "unspecified"},
            }
        )
    steps.append(
        {
            "primitive_type": "REPORT_STATUS",
            "target_node": destination_node,
            "params": {
                "message": (f"Mission complete at {intent.get('destination') or destination_node}")
            },
        }
    )
    # One robot runs the whole chain; its cargo needs what the loaded box needs, and (as the validator demands
    # on the LLM path) a robot that carries cargo: TRANSPORT_HEAVY, when the chain loads a catalog box.
    derived = derive_requirements(
        steps, lambda step: None if step["primitive_type"] == "REPORT_STATUS" else "cargo"
    )
    if any("box" in step["params"] for step in derived):
        derived = [
            step
            if step["primitive_type"] == "REPORT_STATUS"
            else {**step, "required_capability": "TRANSPORT_HEAVY"}
            for step in derived
        ]
    return derived


def _ordered_tasks(intent: dict, start: int = 1) -> list[dict]:
    return [
        {**step, "sequence_order": order}
        for order, step in enumerate(plan_steps(intent)[start - 1 :], start=start)
    ]


def make_execution_node(db=None, redis_client=None):
    async def wake_dispatcher(mission_id: str | None) -> None:
        if redis_client is not None and mission_id:
            await redis_client.publish_mission_new(mission_id)

    async def plan_fresh(state: WorkflowState, mission_id: str | None) -> dict:
        dag = state.get("dag_plan")
        intent = state.get("intent")
        if dag:
            tasks = dag["steps"]
        elif intent and intent.get("destination_node"):
            tasks = _ordered_tasks(intent)
        else:
            reason = state.get("error") or "mission intent is missing or ungrounded"
            logger.warning("Mission %s not sequenced: %s", mission_id, reason)
            return {"tasks": [], "status": "REJECTED", "error": reason}
        rows = []
        if db is not None and mission_id:
            if (
                dag
                and not state.get("resuming_plan")
                and not await db.record_mission_interpretation(mission_id, dag)
            ):
                return {}
            rows = await db.create_tasks_batch(
                mission_id,
                tasks,
                from_parsed=True,
            )
            if not rows:
                return {}
        await wake_dispatcher(mission_id)
        status = (
            "COMPLETED" if rows and all(row["status"] == "COMPLETED" for row in rows) else "PLANNED"
        )
        logger.info("Mission %s has %d primitives", mission_id, len(rows))
        return {"tasks": rows, "status": status}

    async def replan(state: WorkflowState, mission_id: str | None, failure: dict) -> dict:
        intent = state.get("intent")
        if db is not None and mission_id and not intent:
            intent = await db.get_mission_plan(mission_id)
        if db is not None and intent and "steps" in intent and failure.get("event_id"):
            if not await db.resolve_task_failure(failure, Decision.RETRY):
                return {}
            await wake_dispatcher(mission_id)
            return {"status": "PLANNED"}
        if db is None or not intent or not intent.get("destination_node"):
            reason = "replan impossible: no grounded mission plan available"
            logger.warning("Mission %s: %s", mission_id, reason)
            if db is not None and failure.get("event_id"):
                await db.resolve_task_failure(failure, Decision.ESCALATE)
                return {
                    "tasks": [],
                    "decision": Decision.ESCALATE,
                    "status": "ESCALATED",
                    "error": reason,
                }
            return {"tasks": [], "status": "REPLAN_FAILED", "error": reason}

        failed = await db.get_task(failure["task_id"]) if failure.get("task_id") else None
        first_order = int(failed["sequence_order"]) if failed else 1
        remaining = _ordered_tasks(intent, start=first_order)
        recorded = bool(failure.get("event_id"))
        if not remaining:
            if recorded:
                reason = "replan impossible: failed step is outside the grounded plan"
                await db.resolve_task_failure(failure, Decision.ESCALATE)
                return {
                    "tasks": [],
                    "decision": Decision.ESCALATE,
                    "status": "ESCALATED",
                    "error": reason,
                }
            remaining = [
                {**step, "sequence_order": order}
                for order, step in enumerate(plan_steps(intent), start=first_order)
            ]

        rows = []
        if mission_id:
            options = {"failure": failure} if recorded else {}
            if recorded:
                remaining[0]["params"] = {
                    **remaining[0]["params"],
                    "attempts": failure["attempts"] + 1,
                }
            rows = await db.create_tasks_batch(
                mission_id,
                remaining,
                mission_status="PLANNED",
                delete_from_sequence_order=first_order,
                **options,
            )
        await wake_dispatcher(mission_id)
        logger.info(
            "Mission %s replanned from step %d (%d primitives)", mission_id, first_order, len(rows)
        )
        return {"tasks": rows, "intent": intent, "status": "PLANNED"}

    async def execution_node(state: WorkflowState) -> dict:
        mission_id = state.get("mission_id")
        failure = state.get("failure_context")
        patch = state.get("dag_patch")
        if (
            patch
            and state.get("decision") == Decision.PATCH_DAG
            and db is not None
            and mission_id
            and failure
        ):
            rows = await db.apply_dag_patch(
                mission_id, failure, **patch, reason=state.get("decision_reason", "")
            )
            if not rows:
                return {"status": "PATCH_STALE", "tasks": []}
            await wake_dispatcher(mission_id)
            if redis_client is not None:
                await redis_client.publish_robot_idle(failure["robot_id"])
            return {"status": "PLANNED", "tasks": rows}
        if failure:
            return await replan(state, mission_id, failure)
        return await plan_fresh(state, mission_id)

    return execution_node
