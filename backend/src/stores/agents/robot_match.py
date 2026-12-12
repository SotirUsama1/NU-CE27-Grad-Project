"""Whether a fleet entry can run a step: the validator's twin of the claim query's robot predicate
(models/eligible_sql.py; regression_tests/test_box_requirements.py checks they agree). Moved out of the validator
(C7 T008)."""

from __future__ import annotations

from stores.agents.interpretation import TaskRequirements


def robot_meets_requirements(
    robot: dict, required_capability: str | None, requirements: TaskRequirements
) -> bool:
    """Match a fleet entry using the same optional constraints as the claim query."""
    capabilities = set(robot.get("capabilities") or [])
    required = set(requirements.required_capabilities)
    if required_capability is not None:
        required.add(required_capability)
    if not required <= capabilities:
        return False

    specs = robot.get("specs") or {}
    weight = specs.get("max_payload_kg")
    payload_limit = (
        weight if isinstance(weight, (int, float)) and not isinstance(weight, bool) else 0
    )
    shapes = specs.get("supported_shapes")
    return (
        (
            "min_payload_kg" not in requirements.model_fields_set
            or payload_limit >= requirements.min_payload_kg
        )
        and (
            not requirements.required_shape
            or (isinstance(shapes, list) and requirements.required_shape in shapes)
        )
        and _shelf_ok(specs, requirements)
    )


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _shelf_ok(specs: dict, requirements: TaskRequirements) -> bool:
    """Shelf level and shelf box size: a robot whose specs omit shelf_levels or max_shelf_box_m is not
    constrained by that key; a present but malformed value makes it ineligible (TaskModel agrees)."""
    asked = requirements.model_fields_set
    if "required_shelf_levels" in asked and "shelf_levels" in specs:
        levels = specs["shelf_levels"]
        if not isinstance(levels, list) or not set(requirements.required_shelf_levels) <= {
            level for level in levels if _number(level)
        }:
            return False
    limits = specs.get("max_shelf_box_m")
    for key, field in (("depth", "shelf_box_depth_m"), ("width", "shelf_box_width_m")):
        if field not in asked or "max_shelf_box_m" not in specs:
            continue
        limit = limits.get(key) if isinstance(limits, dict) else None
        if not _number(limit) or limit < getattr(requirements, field):
            return False
    return True
