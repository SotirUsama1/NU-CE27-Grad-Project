"""Supervisory triage of a failure without a DAG patch (split out of supervisory.py): the LLM picks RETRY,
REPLAN or ESCALATE when configured; a deterministic keyword / attempt-budget heuristic otherwise."""

from __future__ import annotations

import logging
from typing import Any

from stores.agents.interpretation import extract_json
from stores.agents.prompts import build_supervisory_messages
from stores.agents.state import Decision

logger = logging.getLogger(__name__)

#: Failure signatures that point at the route/goal rather than bad luck.
_BLOCKED_SIGNALS = (
    "blocked",
    "obstacle",
    "pinned",
    "unreachable",
    "no valid",
    "collision",
    "infeasible",
    "costmap",
    "goal in",
)


def fallback_decision(failure_context: dict[str, Any], attempts: int, max_retries: int) -> str:
    """Deterministic triage when no LLM decided (or it misbehaved)."""
    if attempts >= max_retries:
        return Decision.ESCALATE
    haystack = str(failure_context).lower()
    if any(signal in haystack for signal in _BLOCKED_SIGNALS):
        return Decision.REPLAN
    return Decision.RETRY


async def triage_simple(llm, failure: dict, attempts: int, budget: int) -> tuple[str, str]:
    """(decision, reason)."""
    decision: str | None = None
    reason = ""
    if llm is not None and attempts < budget:
        try:
            messages = build_supervisory_messages(failure, attempts, budget)
            response = await llm.ainvoke(messages)
            raw = extract_json(response.content)
            candidate = str(raw.get("decision", "")).strip().upper()
            if candidate in (Decision.RETRY, Decision.REPLAN, Decision.ESCALATE):
                decision = candidate
                reason = str(raw.get("reason", "")) or reason
            else:
                logger.warning("LLM triage returned invalid decision %r", candidate)
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM triage failed; using heuristics: %s", exc)
    if decision is None:
        decision = fallback_decision(failure, attempts, budget)
        reason = reason or (
            f"deterministic triage (attempts {attempts}/{budget}, no LLM decision available)"
        )
    return decision, reason
