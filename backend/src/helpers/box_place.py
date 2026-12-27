"""Where a box stands. A pick of a box off another box's spot names two boxes: the box (its item) and the spot (its
target). ``STANDS_AT`` on the step says that this is meant (H04, 2026-12-27: swap A-021 and D-114, then take A-021
to the dock); compact/expand.py writes it, because it knows where the plan or an earlier mission put the box."""

from __future__ import annotations

from typing import Any

STANDS_AT = "stands_at"
SIZE = ("depth_m", "width_m")


def stands_at(box: str, node: str) -> dict[str, str]:
    """The mark for a pick of ``box`` at ``node``: only when that is another box's spot."""
    return {STANDS_AT: node} if node != box and node.startswith("box_") else {}


def on_spot(entry: dict[str, Any], spot: dict[str, Any]) -> dict[str, Any]:
    """The box's catalog entry (mass, size) with the shelf and the pick place of the spot it stands on now."""
    own, shelf = entry.get("shelf"), spot.get("shelf")
    if own and shelf:
        shelf = {**shelf, **{key: own[key] for key in SIZE}}
    return {**entry, "shelf": shelf, "approach": spot.get("approach")}


def grounding(box: tuple[str, dict[str, Any]]) -> dict[str, Any]:
    """Where a box stands, recorded on its load step for rack coordination (C3/C4c); not a navigation target."""
    box_id, entry = box
    shelf = entry.get("shelf") or {}
    approach = entry.get("approach") or {}
    return {
        "id": box_id,
        "rack": shelf.get("rack"),
        "side": shelf.get("side"),
        "level": shelf.get("level"),
        "approach_id": approach.get("approach_id"),
    }
