"""Boxes no robot can pick in Gazebo: static models in the world (data/box_catalog.json ``movable`` false), and
shelf boxes with no pick place in front of them (``approach`` null: Gazebo has no ``shelf_box_*`` place, S9b
2026-12-14: A-007). Only when FIXED_BOXES_UNPICKABLE is set (tests/run_gazebo_l.sh): the offline benchmark and
its held-out set keep every box movable, as they were written."""

from __future__ import annotations

from typing import Any

from helpers.box_catalog import box_conflicts, load_boxes
from helpers.config import get_settings

FIXED = "fixed in place"
NO_PLACE = "no pick place in front of it"


def unpickable(entry: dict[str, Any]) -> str | None:
    """Why no robot can pick the catalog entry's box, or None (always None without FIXED_BOXES_UNPICKABLE)."""
    if not get_settings().FIXED_BOXES_UNPICKABLE:
        return None
    if entry.get("movable") is False:
        return FIXED
    return NO_PLACE if entry.get("shelf") and entry.get("approach") is None else None


def load_box_errors(steps: list[dict[str, Any]]) -> list[str]:
    """box_catalog.box_conflicts, plus one diagnostic per load step of a box fixed in place."""
    errors = box_conflicts(steps)
    for step in steps:
        for box_id, entry in load_boxes(step):
            if why := unpickable(entry):
                where = f"Step {step['step_key']!r}" if step.get("step_key") else "The load step"
                errors.append(
                    f"{where} (WAIT_FOR_LOAD) loads box {box_id} ({entry['label']}): {why} in the "
                    "simulation, so no robot can pick it up. Choose a box a robot can pick."
                )
    return errors
