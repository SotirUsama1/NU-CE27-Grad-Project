"""A legacy mission intent as its primitive sequence (split out of execution.py):

    NAVIGATE_TO -> WAIT_FOR_LOAD -> NAVIGATE_TO -> WAIT_FOR_UNLOAD -> REPORT_STATUS

(a mission without an item skips the load and unload).
"""

from __future__ import annotations

from helpers.box_catalog import derive_requirements


def plan_steps(intent: dict) -> list[dict]:
    """Canonical primitive steps for one grounded intent."""
    item = intent.get("item")
    source_node = intent.get("source_node")
    destination_node = intent.get("destination_node")
    is_transport = (intent.get("mission_type") == "TRANSPORT") or bool(item)
    steps: list[dict] = []
    if source_node:
        steps.append(
            {
                "primitive_type": "NAVIGATE_TO",
                "target_node": source_node,
                "params": {"purpose": "PICK_UP"},
            }
        )
    if is_transport and source_node:
        steps.append(
            {
                "primitive_type": "WAIT_FOR_LOAD",
                "target_node": source_node,
                "params": {"item": item} if item else {"cargo": "unspecified"},
            }
        )
    steps.append(
        {
            "primitive_type": "NAVIGATE_TO",
            "target_node": destination_node,
            "params": {"purpose": "DELIVER" if is_transport else "NAVIGATE"},
        }
    )
    if is_transport:
        steps.append(
            {
                "primitive_type": "WAIT_FOR_UNLOAD",
                "target_node": destination_node,
                "params": {"item": item} if item else {"cargo": "unspecified"},
            }
        )
    steps.append(
        {
            "primitive_type": "REPORT_STATUS",
            "target_node": destination_node,
            "params": {
                "message": (f"Mission complete at {intent.get('destination') or destination_node}")
            },
        }
    )
    # One robot runs the whole chain; its cargo needs what the loaded box needs, and (as the validator demands
    # on the LLM path) a robot that carries cargo: CARRY, when the chain loads a catalog box.
    derived = derive_requirements(
        steps, lambda step: None if step["primitive_type"] == "REPORT_STATUS" else "cargo"
    )
    if any("box" in step["params"] for step in derived):
        derived = [
            step
            if step["primitive_type"] == "REPORT_STATUS"
            else {**step, "required_capability": "CARRY"}
            for step in derived
        ]
    return derived


def ordered_tasks(intent: dict, start: int = 1) -> list[dict]:
    return [
        {**step, "sequence_order": order}
        for order, step in enumerate(plan_steps(intent)[start - 1 :], start=start)
    ]
