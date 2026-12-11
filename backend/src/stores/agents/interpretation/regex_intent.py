"""The rule-based (M0) interpreter: two canonical phrasings, anything else is rejected."""

from __future__ import annotations

import re

_ITEM_VERB = r"(?:move|carry|bring|transport|take|shuttle|ferry|deliver)\b"
_GO_TO = r"(?:go|navigate|drive|head|travel)\s+to\b"


def regex_intent(text: str) -> dict:
    """Deterministic intent extraction for LLM-free operation.

    Handles the canonical phrasings ("move X from A to B", "go to A");
    raises ``ValueError`` for anything else so the mission is rejected
    instead of guessed.
    """
    flat = " ".join(str(text or "").split())
    moved = re.search(
        _ITEM_VERB + r"\s+(?P<item>.+?)\s+from\s+(?P<source>.+?)\s+to\s+"
        r"(?P<destination>.+?)\s*[.?!]?$",
        flat,
        flags=re.IGNORECASE,
    )
    if moved:
        return {
            "mission_type": "TRANSPORT",
            "item": moved.group("item"),
            "source": moved.group("source"),
            "destination": moved.group("destination"),
            "notes": None,
        }
    go = re.search(_GO_TO + r"\s+(?P<destination>.+?)\s*[.?!]?$", flat, flags=re.IGNORECASE)
    if go:
        return {
            "mission_type": "NAVIGATE",
            "item": None,
            "source": None,
            "destination": go.group("destination"),
            "notes": None,
        }
    raise ValueError("no LLM configured and the mission text matches no known pattern")
