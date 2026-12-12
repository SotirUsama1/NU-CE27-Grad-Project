"""M0+ as a chat-model stand-in: it reads the same messages as the LLM and answers in the compact format, so its
plan goes through the same reader, expansion and validator (D8)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

from benchmarks.rules.message import read_brief
from benchmarks.rules.plan import plan


def triage(context: dict) -> dict:
    """The rule supervisor (spec S8): RETRY while attempts are left, else ESCALATE; it cannot replan."""
    if context.get("attempts", 0) < context.get("max_retries", 0):
        return {"decision": "RETRY", "reason": "M0+ rule: retry the failed step"}
    return {"decision": "ESCALATE", "reason": "M0+ rule: retries used up"}


class RulePlanner:
    async def ainvoke(self, messages: Any):
        try:  # the supervisory step sends its context as JSON
            context = json.loads(messages[-1][1])
        except (TypeError, ValueError, IndexError, KeyError):
            context = None
        if isinstance(context, dict) and "failure_context" in context:
            answer = triage(context)
        else:
            answer = plan(read_brief(messages))
        return SimpleNamespace(content=json.dumps(answer), usage_metadata={})
