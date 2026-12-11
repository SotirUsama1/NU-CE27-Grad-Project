"""JSON plumbing for LLM answers (shared with the supervisory triage)."""

from __future__ import annotations

import json
import re
from typing import Any


def extract_json(content: Any) -> dict:
    """Pull the first JSON object out of an LLM response ``content``.

    Accepts plain strings (with or without ```json fences), dict content
    (structured output) and content-block lists. Raises ``ValueError`` for
    anything that is not a JSON object.
    """
    if isinstance(content, dict):
        return content
    if isinstance(content, (list, tuple)):
        content = " ".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    text = str(content).strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object found in the LLM response")
    data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise TypeError("the LLM response is not a JSON object")
    return data
