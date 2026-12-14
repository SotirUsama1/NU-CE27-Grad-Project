"""Supervisor answers that act on what the robot sees (docs/plans/PLAN.md, group 3; values.seen):
CLEAR_WAY {robot}: an IDLE robot listed in values.seen moves to a wait spot (tasks/parking), then the step runs
again; WAIT {seconds}: the step runs again after that time. Both are a RETRY with task params, and count as one."""

from __future__ import annotations

import time
from typing import Literal

from stores.agents.dag_recovery import NonEmptyString, SupervisoryDecision
from stores.agents.state import Decision

MOVES = ("CLEAR_WAY", "WAIT")
WAIT_S = (5, 120)


class TriageDecision(SupervisoryDecision):
    decision: Literal["RETRY", "REPLAN", "PATCH_DAG", "ESCALATE", "CLEAR_WAY", "WAIT"]
    robot: NonEmptyString | None = None
    seconds: int | None = None


def move_outcome(
    decision: TriageDecision, failure: dict, history: list
) -> tuple[dict | None, list[str]]:
    """(the RETRY with its params, []) for a valid CLEAR_WAY or WAIT; (None, errors) for the LLM otherwise."""
    if decision.decision == "WAIT":
        if decision.seconds is None or not WAIT_S[0] <= decision.seconds <= WAIT_S[1]:
            return None, [f"WAIT needs seconds between {WAIT_S[0]} and {WAIT_S[1]}."]
        params = {"wait_until": time.time() + decision.seconds}
    else:
        robots = ((failure.get("values") or {}).get("seen") or {}).get("robots") or []
        row = next((r for r in robots if r["id"] == decision.robot), None)
        if row is None:
            names = [r["id"] for r in robots]
            return None, [
                f"CLEAR_WAY robot {decision.robot!r} is not in values.seen.robots {names}."
            ]
        if row.get("status") != "IDLE":
            busy = f"CLEAR_WAY: {decision.robot} is {row.get('status')}, not IDLE"
            return None, [busy + ": only an idle robot is moved; for a busy one answer WAIT."]
        params = {"clear_way": decision.robot}
    reason = f"{decision.decision}: {decision.reason}"
    return {
        "decision": Decision.RETRY,
        "decision_reason": reason,
        "retry_params": params,
        "supervisory_history": history,
    }, []
