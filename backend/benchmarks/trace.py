"""Per-case failure trace: where a benchmark case went wrong and why.

Each case records every LLM call (phase, outcome, latency, tokens, raw text), every validator attempt
(stage and exact errors, from the graph's ``validation_history``), the rule-based rejection reason, failed
tasks and supervisory decisions. ``failure_stage`` names the first cause of a failed case, so the summary
can count failures by cause instead of reporting one success rate.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

RAW_LIMIT = 4000  # characters of raw LLM output kept per call

# Every value failure_stage can take, in pipeline order.
FAILURE_STAGES = (
    "none",                # the case met its expectation (SR == 1)
    "llm_timeout",         # last planner attempt: the model did not answer in time
    "llm_request",         # last planner attempt: the request failed otherwise
    "json_parse",          # last planner attempt: no JSON object in the answer
    "schema",              # last planner attempt: JSON did not match the DAG schema
    "planner_infeasible",  # the planner declared the mission infeasible
    "validator",           # last planner attempt: the validator rejected the DAG
    "rule_parse",          # rule-based baseline could not parse or ground the text
    "false_accept",        # a mission that should be rejected was accepted
    "execution_timeout",   # tasks did not finish within the execution limit
    "escalated",           # recovery escalated to a human
    "execution",           # a task failed and the mission did not complete
    "goal_mismatch",       # the expected status was reached but goals/dependencies were not met
)


def failure_stage(
    *, expected: str, status: str, success: bool, attempts: list[dict], tasks: list[dict]
) -> str:
    if success:
        return "none"
    if expected == "REJECTED" and status != "REJECTED":
        return "false_accept"
    if status == "REJECTED":
        if not attempts:
            return "rule_parse"
        last = attempts[-1]
        if last["stage"] == "llm_request":
            return "llm_timeout" if last.get("exception") == "TimeoutError" else "llm_request"
        return last["stage"]
    if status == "TIMED_OUT":
        return "execution_timeout"
    if status == "ESCALATED":
        return "escalated"
    if status != expected or any(task["status"] == "FAILED" for task in tasks):
        return "execution"
    return "goal_mismatch"


def build_trace(
    *,
    expected: str,
    status: str,
    success: bool,
    states: list[dict[str, Any]],
    tasks: list[dict],
    mission: dict,
    llm_calls: list[dict],
) -> dict:
    attempts = [entry for state in states for entry in state.get("validation_history") or []]
    rule_rejection = next(
        (
            state.get("error")
            for state in states
            if state.get("status") == "REJECTED" and not state.get("validation_history")
        ),
        None,
    )
    plan = mission.get("plan") or {}
    return {
        "failure_stage": failure_stage(
            expected=expected, status=status, success=success, attempts=attempts, tasks=tasks
        ),
        "validator_attempts": attempts,
        "rule_rejection": rule_rejection,
        "llm_calls": llm_calls,
        "failed_tasks": [
            {
                "step_key": task.get("step_key"),
                "primitive_type": task["primitive_type"],
                "target_node": task.get("target_node"),
                "robot": task.get("assigned_robot_id"),
            }
            for task in tasks
            if task["status"] == "FAILED"
        ],
        "supervisory": [
            {"decision": state.get("decision"), "reason": state.get("decision_reason")}
            for state in states
            if state.get("decision")
        ],
        "supervisory_history": plan.get("supervisory_history", []),
    }


def stage_counts(rows: list[dict]) -> dict[str, int]:
    counts = Counter(row.get("trace", {}).get("failure_stage", "untraced") for row in rows)
    return {stage: counts[stage] for stage in (*FAILURE_STAGES, "untraced") if counts[stage]}
