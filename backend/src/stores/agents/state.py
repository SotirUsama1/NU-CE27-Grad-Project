"""Shared workflow state and vocabulary for the CyberScape agent graph.

Phase 6: one ``WorkflowState`` TypedDict flows through every node; LangGraph
merges each node's returned partial dict into it. Node names and the triage
decision vocabulary live here so graph wiring, nodes and tests all agree.
"""

from __future__ import annotations

from typing import Any, TypedDict

# Graph node names.
INTERPRETATION = "interpretation"
VALIDATOR = "validator"
EXECUTION = "execution"
SUPERVISORY = "supervisory"
RETRY = "retry"

# State channel written by the supervisory node (routed on by graph.py).
DECISION = "decision"


class Decision:
    """Supervisory triage outcomes (plan 6.4)."""

    REPLAN = "REPLAN"  # plan a fresh sequence from the failed step onward
    RETRY = "RETRY"  # re-queue the same task (transient failure)
    PATCH_DAG = "PATCH_DAG"
    ESCALATE = "ESCALATE"  # hold the robot for a human
    ASK_PERSON = "ASK_PERSON"  # wait for a person to approve another place (ask_person.py)
    CANCELED = "CANCELED"  # goal was canceled; end graph gracefully without maintenance

    ALL = (REPLAN, RETRY, PATCH_DAG, ESCALATE, ASK_PERSON, CANCELED)


class WorkflowState(TypedDict, total=False):
    """State channels of the agent workflow graph.

    Keys are written by the node that owns them:

    * ``mission_id`` / ``text``  - the new-mission entry (worker/API),
    * ``failure_context``        - the navigation failure entry: a task-scoped
      event dict carrying the ``FailureContext`` fields (robot_id, goal_id,
      status, node_id, goal_pose, values, reason) plus ``task_id``,
      ``mission_id`` and ``attempts``,
    * ``intent``                 - the grounded mission intent (interpretation),
    * ``planning_failure``       - why the last planner call gave no candidate
      (``{"stage": "llm_request", "exception": ...}`` or ``{"stage": "json_parse"}``),
    * ``validation_history``     - one entry per validator attempt: attempt number,
      stage (llm_request, json_parse, schema, planner_infeasible, validator,
      accepted) and the exact errors, kept for evaluation,
    * ``tasks``                  - the persisted primitive task rows (execution),
    * ``decision`` / ``decision_reason`` - the triage outcome (supervisory),
    * ``error`` / ``status``     - failure text and a workflow summary stamp.
    """

    mission_id: str
    text: str
    failure_context: dict[str, Any]
    intent: dict[str, Any]
    dag_candidate: dict[str, Any] | None
    compact_candidate: dict[str, Any] | None  # the raw answer of the "compact" prompt variant (C6)
    kept_targets: dict[str, str]  # box -> end place of a refused exchange (compact/exchange.py)
    planning_error: str | None
    planning_failure: dict[str, Any] | None
    validation_history: list[dict[str, Any]]
    dag_plan: dict[str, Any]
    resuming_plan: bool
    validation_errors: list[str]
    validation_attempts: int
    retry_validation: bool
    dag_patch: dict[str, Any]
    supervisory_history: list[dict[str, Any]]
    decision: str
    decision_reason: str
    retry_params: dict[
        str, Any
    ]  # params a RETRY adds to the task: wait_until, clear_way (clear_way.py)
    tasks: list[dict[str, Any]]
    error: str
    status: str
