"""Planners that are not the model: the C5 controls (one hand-written DAG per case) and M0+ (C6 rules)."""

from __future__ import annotations

from .planning import ScriptedPlanner, control_dag
from .rules import RulePlanner

M0_PLUS = "m0plus"


def scripted_planner(case: str, kind: str):
    """kind: "parallel" or "sequential" (C5 controls) or "m0plus" (the C6 rule planner)."""
    if kind == M0_PLUS:
        return RulePlanner()
    return ScriptedPlanner(control_dag(case, sequential=kind == "sequential"))
