"""Which robots can pick and carry each box in the facts (C6 T015c).

The prompt states what the validator checks anyway, before the planner chooses: the same requirements
(helpers.box_catalog.box_requirements) and the same robot check (validator.robot_meets_requirements) on the fleet
catalog. The planner still chooses the boxes and the order; it no longer compares sizes itself.
"""

from __future__ import annotations

from typing import Any

from helpers.box_catalog import box_requirements, find_box
from helpers.fixed_boxes import unpickable
from helpers.fleet import fleet_catalog
from helpers.fleet_parts import CARRY

WHY = {
    "min_payload_kg": "too heavy",
    "required_shelf_levels": "shelf level out of reach",
    "shelf_box_depth_m": "too deep",
    "shelf_box_width_m": "too wide",
}


def carriers(box_id: str) -> dict[str, list[str]]:
    """robot id -> what stops it from picking and carrying the box ([] = it can); robots that carry nothing are
    left out. {} for a box outside the catalog."""
    # At call time: the validator imports the interpretation package, which loads this prompts package.
    from stores.agents.interpretation.schema import TaskRequirements
    from stores.agents.robot_match import robot_meets_requirements

    box = find_box(box_id)
    if box is None:
        return {}
    derived = box_requirements([box])
    found: dict[str, list[str]] = {}
    for robot_id, profile in sorted(fleet_catalog().items()):
        if CARRY not in profile["capabilities"]:
            continue
        if why := unpickable(box[1]):  # Gazebo runs: static, or no pick place (helpers.fixed_boxes)
            found[robot_id] = [why]
            continue
        robot = {"id": robot_id, **profile}
        found[robot_id] = [
            WHY.get(key, key)
            for key, value in derived.items()
            if not robot_meets_requirements(
                robot, CARRY, TaskRequirements.model_validate({key: value})
            )
        ]
    return found


def with_carriers(fact: dict[str, Any]) -> dict[str, Any]:
    """The fact plus robots_that_can_carry; when that is empty, why_none: each robot's reasons."""
    found = carriers(fact["id"]) if fact.get("id") else {}
    if not found:
        return fact
    able = [robot for robot, reasons in found.items() if not reasons]
    out = {**fact, "robots_that_can_carry": able}
    if not able:
        out["why_none"] = "; ".join(f"{robot}: {', '.join(why)}" for robot, why in found.items())
    return out
