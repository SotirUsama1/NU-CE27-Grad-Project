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

from stores.agents.replan import replan
from stores.agents.state import Decision, WorkflowState
from stores.agents.steps import ordered_tasks

logger = logging.getLogger(__name__)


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
            tasks = ordered_tasks(intent)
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
            reason = state.get("decision_reason", "")
            if (
                "handover" in patch
            ):  # HANDOVER (stores/agents/handover.py), applied by models/handover.py
                rows = await db.apply_handover(
                    mission_id, failure, **patch["handover"], reason=reason
                )
            else:
                rows = await db.apply_dag_patch(mission_id, failure, **patch, reason=reason)
            if not rows:
                return {"status": "PATCH_STALE", "tasks": []}
            await wake_dispatcher(mission_id)
            if redis_client is not None:
                await redis_client.publish_robot_idle(failure["robot_id"])
            return {"status": "PLANNED", "tasks": rows}
        if failure:
            return await replan(db, wake_dispatcher, state, mission_id, failure)
        return await plan_fresh(state, mission_id)

    return execution_node
