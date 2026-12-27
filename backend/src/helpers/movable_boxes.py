"""Every box that can be moved, for a mission that names no box and no rack ("the two boxes that move in zone C",
"everything except zone A"; H10 and H23, 2026-12-25: with no facts the planner refused them).

The planner reads which of them the mission means; the code does not guess zones from words. Only where the world
has fixed boxes (FIXED_BOXES_UNPICKABLE: 50 of 575 move): offline every box moves and the list would be all of them.
"""

from __future__ import annotations

from typing import Any

from helpers.box_catalog import box_catalog, mentioned_box_facts
from helpers.config import get_settings
from helpers.fixed_boxes import unpickable


def movable_box_facts() -> list[dict[str, Any]]:
    """Facts of every box a robot can pick, each with its zone and rack, ordered by label."""
    if not get_settings().FIXED_BOXES_UNPICKABLE:
        return []
    return [
        {
            **mentioned_box_facts(entry["label"])[0],
            "zone": entry["label"][0],
            "rack": (entry.get("shelf") or {}).get("rack"),
        }
        for entry in sorted(box_catalog().values(), key=lambda e: e["label"])
        if unpickable(entry) is None
    ]
