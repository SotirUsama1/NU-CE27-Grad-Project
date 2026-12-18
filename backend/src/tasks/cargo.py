"""WAIT_FOR_LOAD / WAIT_FOR_UNLOAD of a claimed task: a pause without robots (sim_mock), PICK / PLACE by pick.py
through stores.ros.pick_store on robots (C6 T021).

A PLACE at a box's node puts the box onto that box's shelf spot (an exchange, pick.py --spot), at the dock onto
the conveyor, whose belt carries it to the truck; elsewhere on the floor. A box meant for the conveyor that ends
on the floor beside it is not a verified delivery. A failed pick or place comes back as a NavigationResult of action "pick" with pick.py's status in its
reason, as benchmarks.faults does in sim_mock, for the supervisory step.
"""

from __future__ import annotations

import asyncio

from helpers.config import get_settings
from stores.ros.RosBridgeStore import GoalStatus, NavigationResult

ON_CONVEYOR = "PLACED_ON_CONVEYOR"
DONE = {
    "WAIT_FOR_LOAD": ("CARRYING",),
    "WAIT_FOR_UNLOAD": ("PLACED", ON_CONVEYOR, "PLACED_BADLY"),
}
CONVEYOR_NODE = "dock"  # "shipping dock conveyor", also the truck


def pick_request(primitive: str, target: str | None, item: str | None) -> tuple[str, str | None]:
    """(mode, spot) for the pick bridge; a pick off the box's own spot (moved there, T022a) names its place."""
    if primitive == "WAIT_FOR_LOAD":
        return "pick", None if target == item else target
    if target and target.startswith("box_"):
        return "shelf", target
    if target == CONVEYOR_NODE:
        return "conveyor", None
    return "floor", None


async def handle_cargo(picker, robot_id: str, task: dict) -> tuple[NavigationResult | None, dict]:
    """(failure or None, the task's completion params)."""
    primitive, target = task["primitive_type"], task.get("target_node")
    item = (task.get("params") or {}).get("item")
    params = {
        "cargo_verified": True,
        "action": primitive,
        "handled_by": robot_id,
        "node": target,
        "item": item,
    }
    if picker is None:
        await asyncio.sleep(get_settings().LOAD_UNLOAD_DELAY_S)
        return None, params
    mode, spot = pick_request(primitive, target, item)
    result = await picker.run(robot_id, item, mode, spot)
    status = str(result.get("status") or "ERROR")
    if status in DONE[primitive]:
        verified = status == ON_CONVEYOR if mode == "conveyor" else status != "PLACED_BADLY"
        return None, {**params, "pick_status": status, "cargo_verified": verified}
    values = {
        "reason": f"{status}: {result.get('error') or ''}".strip(),
        "pick_status": status,
        "node_id": target,
    }
    failure = NavigationResult(
        f"pick:{task['id']}", "pick", GoalStatus.STATUS_ABORTED, False, values
    )
    return failure, params
