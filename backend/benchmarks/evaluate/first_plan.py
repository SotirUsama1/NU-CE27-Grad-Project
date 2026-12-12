"""The first planning answer of a run, as the model gave it."""

from __future__ import annotations

from pydantic import ValidationError

from stores.agents.compact import CompactPlan, expand_plan
from stores.agents.interpretation import extract_json


def as_dag(answer: dict) -> dict:
    """A compact answer (steps with "do", C6) expanded into the primitive steps it stands for; any other answer,
    or a compact one the schema rejects, as it is."""
    steps = answer.get("steps")
    if not (
        isinstance(steps, list) and steps and all(isinstance(s, dict) and "do" in s for s in steps)
    ):
        return answer
    try:
        return expand_plan(CompactPlan.model_validate(answer))
    except ValidationError:
        return answer


def first_plan(llm_calls: list[dict]) -> dict | None:
    """The first planning answer parsed as JSON, a compact one expanded (None if the model gave none)."""
    planning = [call for call in llm_calls if call.get("phase") == "planning"]
    if not planning or planning[0].get("outcome") != "ok":
        return None
    try:
        parsed = extract_json(planning[0].get("raw_full", planning[0].get("raw", "")))
    except (TypeError, ValueError):
        return None
    return as_dag(parsed) if isinstance(parsed, dict) else None
