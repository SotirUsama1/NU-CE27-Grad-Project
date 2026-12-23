"""Part D, HANDOVER (docs/plans/RECOVERY_PLAN.md): a robot that cannot get the box it holds to the goal puts it on
a free shelf spot, and another carrier picks it up from there and finishes the delivery. The robot goes back to
IDLE (the user's choice, 2026-12-23), not to MAINTENANCE.

``handover_plan`` is the one check, used by the failure's ``values.handover`` (tasks/handover_offer.py) and by the
decision (stores/agents/handover.py): the failed drive belongs to a box's group, this robot has loaded and still
holds the box, the group's only step left is its unload, and a free shelf spot fits the box and suits this robot and
at least one other carrier. The spot is the box's own one when it is free (it fits, and the robot came from there),
else the nearest free spot whose own box was at least as big.
"""

from __future__ import annotations

import math

from helpers.box_catalog import box_catalog, box_requirements, load_box
from helpers.live_state import replay
from stores.agents.interpretation.schema import TaskRequirements
from stores.agents.robot_match import robot_meets_requirements

SPOTS_TRIED = 6  # free spots looked at besides the box's own, nearest first
HO = "~ho"  # the key mark of a handover's steps (handover.py): H12 handover run 2, 2026-12-23, offered a second
# handover from the drive to the first one's spot, whose new keys would clash with the first one's


def handover_plan(
    tasks: list[dict], failure: dict, fleet: list[dict], moves: list[dict], xy=None
) -> tuple[dict | None, str]:
    """(plan, "") or (None, why not). plan: spot, level, to (robots that can take over), box, failed, load, unload."""
    held, why = carried(tasks, failure, moves)
    if held is None:
        return None, why
    robot, failed, box_id, entry = failure["robot_id"], held["failed"], held["box"], held["entry"]
    if HO in failed.get("step_key", "") or (failed.get("params") or {}).get("handed_from"):
        return None, "this drive is part of a handover already: RETRY it or ESCALATE"
    me = next((r for r in fleet if r["id"] == robot), None)
    others = [r for r in fleet if r["id"] != robot and r.get("status") != "MAINTENANCE"]
    catalog, need = box_catalog(), box_requirements([(box_id, entry)])
    free = [s for s in held["free"] if s != failed.get("target_node")]  # not the goal out of reach
    for spot in fitting_spots(box_id, free, catalog, entry, xy)[: SPOTS_TRIED + 1]:
        level = catalog[spot]["shelf"]["level"]
        req = TaskRequirements.model_validate({**need, "required_shelf_levels": [level]})
        to = [r["id"] for r in others if robot_meets_requirements(r, "CARRY", req)]
        if me is not None and to and robot_meets_requirements(me, "CARRY", req):
            plan = {"spot": spot, "level": level, "to": to, "box": box_id}
            return {**plan, **{key: held[key] for key in ("failed", "load", "unload")}}, ""
    return None, f"no free shelf spot that {robot} and another carrier can both use for {box_id}"


def carried(tasks: list[dict], failure: dict, moves: list[dict]) -> tuple[dict | None, str]:
    """({box, entry, failed, load, unload, free: free shelf spots}, "") of a failed drive with a held box whose only
    step left is its unload; else (None, why not)."""
    robot = failure.get("robot_id")
    failed = next((t for t in tasks if t["id"] == failure.get("task_id")), None)
    if (
        failed is None
        or failed["primitive_type"] != "NAVIGATE_TO"
        or not failed.get("affinity_group")
    ):
        return None, "HANDOVER is only for a failed drive of a box's group"
    group = [t for t in tasks if t.get("affinity_group") == failed["affinity_group"]]
    load = next(
        (
            t
            for t in group
            if t["primitive_type"] == "WAIT_FOR_LOAD"
            and t["status"] == "COMPLETED"
            and t.get("assigned_robot_id") == robot
        ),
        None,
    )
    pending = [t for t in group if t["status"] == "PENDING"]
    if load is None or (box := load_box(load)) is None:
        return None, f"{robot} has loaded no box in this step's group"
    if len(pending) != 1 or pending[0]["primitive_type"] != "WAIT_FOR_UNLOAD":
        return None, "HANDOVER takes one box whose only step left is its unload"
    box_id, entry = box
    live = replay(moves)
    if box_id not in live.held.get(robot, []):
        return None, f"{robot} does not hold {box_id}"
    held = {"box": box_id, "entry": entry, "failed": failed, "load": load, "unload": pending[0]}
    return {**held, "free": live.free_spots}, ""


def fitting_spots(box_id: str, free: list[str], catalog: dict, entry: dict, xy) -> list[str]:
    size = entry.get("size_m") or [0, 0, 0]
    fits = [
        spot
        for spot in free
        if spot != box_id
        and (catalog.get(spot) or {}).get("shelf")
        and catalog[spot]["size_m"][0] >= size[0]
        and catalog[spot]["size_m"][1] >= size[1]
    ]
    if xy is not None:
        fits.sort(key=lambda s: math.dist(xy, (catalog[s]["pose"]["x"], catalog[s]["pose"]["y"])))
    own = [box_id] if box_id in free and (catalog.get(box_id) or {}).get("shelf") else []
    return own + fits
