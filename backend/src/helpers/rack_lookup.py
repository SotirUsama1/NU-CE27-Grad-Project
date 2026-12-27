"""Boxes on a rack the mission names (C6 US3 AC2): the code lists them, the planner chooses among them.

"rack A2_1", "rack_a2_1" or "rack a2-1" names a rack, and so does "A2-1" alone ("racks D2-0, D2-1 and D5-1", "rack
number D2-0"): no box label looks like it (A-037). "level 2" or "shelf 2" right after it narrows it to that
level. Each box comes with the same facts as a box named by its label (box_catalog.mentioned_box_facts).
"""

from __future__ import annotations

import re
from typing import Any

from helpers.asked import own_words
from helpers.box_catalog import box_catalog, mentioned_box_facts
from helpers.movable_boxes import movable_box_facts

_RACK = re.compile(
    r"(?:\brack[\s_]*|\b(?=[a-d]\d[_-]))([a-d])(\d)[\s_-]?(\d)\b(?:\W+(?:level|shelf)\s*(\d))?",
    re.IGNORECASE,
)


def named_racks(text: str) -> list[tuple[str, int | None]]:
    """(rack id, level or None) for every rack the text names, in order of first mention."""
    found: list[tuple[str, int | None]] = []
    for zone, row, side, level in _RACK.findall(text or ""):
        key = (f"rack_{zone.lower()}{row}_{side}", int(level) if level else None)
        if key not in found:
            found.append(key)
    return found


def rack_of(node: str | None) -> str | None:
    """The rack a place belongs to: a box spot (its box id or its approach "shelf_<box id>"), a rack node, else
    None."""
    catalog = box_catalog()
    node = node or ""
    entry = catalog.get(node) or catalog.get(node.removeprefix("shelf_"))
    if entry is not None:
        return (entry.get("shelf") or {}).get("rack")
    return node if node.startswith("rack_") else None


def rack_box_facts(text: str) -> list[dict[str, Any]]:
    """Facts of every box on each named rack (and level), ordered by rack, level and label, each with its rack."""
    facts: list[dict[str, Any]] = []
    catalog = box_catalog()
    for rack, level in named_racks(text):
        boxes = [
            entry
            for entry in catalog.values()
            if (entry.get("shelf") or {}).get("rack") == rack
            and (level is None or entry["shelf"]["level"] == level)
        ]
        for entry in sorted(boxes, key=lambda e: (e["shelf"]["level"], e["label"])):
            fact = mentioned_box_facts(entry["label"])[0]
            facts.append({**fact, "rack": rack})
    return facts


def mission_box_facts(text: str) -> list[dict[str, Any]]:
    """The boxes the mission names, then those on the racks it names; each box once (its first mention wins). A
    mission that names neither, in the person's own words, gets every box that can be moved too (movable_boxes)."""
    seen: set[str] = set()
    facts: list[dict[str, Any]] = []
    said = own_words(text)
    others = [] if mentioned_box_facts(said) or rack_box_facts(said) else movable_box_facts()
    # a box Claude named in the chat keeps its zone and rack: "all of zone D" means that one too
    whole = {fact["id"]: fact for fact in others}
    for fact in mentioned_box_facts(text) + rack_box_facts(text) + others:
        key = fact["id"] or fact["label"]
        if key not in seen:
            seen.add(key)
            facts.append(whole.get(key, fact))
    return facts
