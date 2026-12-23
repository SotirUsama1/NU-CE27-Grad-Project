"""Supervisory exception triage node (Phase 6).

Evaluates Nav2 ``STATUS_ABORTED`` (6) events and picks the recovery
decision - ``REPLAN`` (fresh sequence from the failed step), ``RETRY``
(re-queue the same task) or ``ESCALATE`` (hold the robot for a human).
An LLM (langchain-openai) refines the triage when configured; a
deterministic keyword/attempt-budget heuristic keeps the system safe and
working with no API key. Non-abort statuses are never triaged.
"""

from __future__ import annotations

import logging

from helpers.config import get_settings
from stores.agents.ask_person import escalate_or_ask
from stores.agents.person_answer import answer_outcome, question_of
from stores.agents.side_effects import cleanup_canceled_goal, hold_robot_for_human
from stores.agents.state import Decision, WorkflowState
from stores.agents.triage_dag import triage_dag
from stores.agents.triage_simple import triage_simple
from stores.ros.RosBridgeStore import GoalStatus

logger = logging.getLogger(__name__)


def make_supervisory_node(
    db=None,
    llm=None,
    max_retries: int | None = None,
    *,
    topo=None,
    redis_client=None,
    enable_closed_loop_patch: bool = True,
):
    """Build the ``supervisory`` node closure over its dependencies."""
    budget = get_settings().SUPERVISOR_MAX_RETRIES if max_retries is None else max_retries

    async def supervisory_node(state: WorkflowState) -> dict:
        failure = dict(state.get("failure_context") or {})
        status = failure.get("status")
        if status == GoalStatus.STATUS_CANCELED and not failure.get("timed_out"):
            logger.info("STATUS_CANCELED (5), task %s: cleanup only", failure.get("task_id"))
            if db is not None:
                if failure.get("event_id"):
                    await db.resolve_task_failure(failure, Decision.CANCELED)
                else:
                    await cleanup_canceled_goal(db, failure)
            return {
                "decision": Decision.CANCELED,
                "decision_reason": "action goal was canceled (STATUS_CANCELED=5); robot released",
                "status": "CANCELED",
            }

        if failure.get("timed_out") or status != GoalStatus.STATUS_ABORTED:
            timed_out = failure.get("timed_out")
            reason = "Navigation timed out" if timed_out else f"unexpected action status {status!r}"
            if db is not None:
                await hold_robot_for_human(db, failure)
            logger.warning("Escalating task %s: %s", failure.get("task_id"), reason)
            return {
                "decision": Decision.ESCALATE,
                "decision_reason": reason,
                "status": "ESCALATED",
            }

        question = await question_of(db, failure)  # Part E: a person was asked about this failure
        if question is not None:
            return await answer_outcome(db, llm, topo, redis_client, failure, question)

        attempts = int(failure.get("attempts") or 0)
        if (
            llm is not None
            and enable_closed_loop_patch
            and attempts < budget
            and topo is not None
            and db is not None
            and failure.get("mission_id")
            and failure.get("event_id")
        ):
            mission = await db.get_mission(failure["mission_id"])
            if mission and "steps" in (mission.get("plan") or {}):
                result = await triage_dag(
                    db, llm, topo, redis_client, mission, failure, attempts, budget
                )
                if result["decision"] == Decision.ESCALATE:
                    result["status"] = "ESCALATED"
                    return await escalate_or_ask(db, llm, topo, redis_client, failure, result)
                return result

        decision, reason = await triage_simple(llm, failure, attempts, budget)

        logger.info("Triage for task %s: %s (%s)", failure.get("task_id"), decision, reason)
        result = {"decision": decision, "decision_reason": reason}
        if decision == Decision.ESCALATE:
            return await escalate_or_ask(db, llm, topo, redis_client, failure, result)
        return result

    return supervisory_node
