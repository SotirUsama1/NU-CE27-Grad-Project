"""The C5/C6 verdicts of one planning case: plan, rejection, runtime and parallelism (split from runtime.py)."""

from __future__ import annotations

from benchmarks.evaluate.first_plan import first_plan
from benchmarks.evaluate.plan_checks import plan_verdict, resolve_choice
from benchmarks.expectations import EXPECTATIONS
from benchmarks.planning import (
    evaluate_parallelism,
    evaluate_rejection,
    evaluate_runtime,
    ground_steps,
    rows_as_steps,
)
from benchmarks.trace import rejection_reason
from stores.topo import TopoGraphStore


def evaluate_case(
    case: str,
    *,
    topo: TopoGraphStore,
    status: str,
    mission: dict,
    tasks: list[dict],
    violations: int,
    attempts: list[dict],
    rule_rejection: str | None,
    full_calls: list[dict],
) -> dict:
    """The C5 verdicts of one planning case (benchmarks/planning.py); never fed back to the system."""
    expectation = EXPECTATIONS[case]
    first = first_plan(full_calls)
    first_steps = first.get("steps") if first else None
    timed_out = bool(attempts) and attempts[0].get("exception") == "TimeoutError"
    result: dict = {
        "first_response": (
            "timeout"
            if timed_out
            else "none"
            if first is None
            else "infeasible"
            if first.get("infeasible_reason") and not first_steps
            else "plan"
        ),
        "attempts": len(attempts),
        "validator_retries": max(0, len(attempts) - 1),
    }
    if expectation.reject_box:
        result["rejection"] = evaluate_rejection(
            expectation,
            status=status,
            task_count=len(tasks),
            reason=rejection_reason(attempts, rule_rejection) if status == "REJECTED" else None,
            attempts=attempts,
            first=first,
            rule_rejection=rule_rejection,
        )
        result["plan_ok"] = result["rejection"]["ok"]
        return result
    result["plan_first"] = (
        plan_verdict(ground_steps(first_steps, topo), expectation, (first or {}).get("rejected"))
        if isinstance(first_steps, list) and first_steps
        else {"ok": False, "first_failed": f"first_response_{result['first_response']}"}
    )
    accepted = (mission.get("plan") or {}).get("steps")
    if status != "REJECTED" and (accepted or tasks):
        rejected = (mission.get("plan") or {}).get("rejected")
        result["plan_accepted"] = plan_verdict(
            accepted or rows_as_steps(tasks), expectation, rejected
        )
    else:
        result["plan_accepted"] = {
            "ok": False,
            "first_failed": "rejected" if status == "REJECTED" else "no_plan",
        }
    expectation = resolve_choice(rows_as_steps(tasks), expectation)
    result["runtime"] = evaluate_runtime(tasks, expectation, status=status, violations=violations)
    result["parallelism"] = evaluate_parallelism(tasks, expectation)
    return result
