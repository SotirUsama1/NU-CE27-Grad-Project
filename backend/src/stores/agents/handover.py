"""The supervisor's HANDOVER (Part D, handover_plan.py): the steps that hand the box over, applied by
models/handover.py in one transaction.

The failed drive and its unload keep their keys for the new carrier, so steps that wait for that unload (a box to
be placed first, H12's order) need no change: the old rows are renamed ``<key>~handed`` and the new ones take the
keys. This robot's group gets a drive to the spot and an unload there (``~ho``); a fresh group ``<group>~ho`` gets
the drive to the spot, the pick from it, the drive to the goal and the unload there, each with
``params.handed_from`` so another robot takes them (tasks/assignment.py).
"""

from __future__ import annotations

from stores.agents.handover_plan import handover_plan
from stores.agents.state import Decision
from stores.redis.blocked_spots import save_offered_spot

HANDOVER = "HANDOVER"
OWN = (
    "navigation_failure",
    "attempts",
    "detour",
    "clear_way",
    "clear_for",
    "clear_ways",
    "wait_until",
)
OWN += ("escalated", "handed_from", "cargo_verified", "pick_status", "action", "handled_by", "node")


async def handover_outcome(
    db, redis, decision, tasks: list, failure: dict, fleet: list, history: list
):
    """(the PATCH_DAG outcome that hands the box over, []) or (None, errors) for the LLM."""
    robot = next((r for r in fleet if r["id"] == failure.get("robot_id")), {})
    xy = (robot["x"], robot["y"]) if robot.get("x") is not None else None
    plan, why = handover_plan(tasks, failure, fleet, await db.list_box_moves(), xy)
    if plan is None:
        return None, [f"HANDOVER not possible: {why}."]
    renames, steps = handover_steps(plan, failure["robot_id"])
    if redis is not None:  # the thing in the way stays: the next carrier's drives go round it
        await save_offered_spot(redis, failure, decision.reason)
    patch = {
        "renames": renames,
        "cancel_ids": [plan["unload"]["id"]],
        "new_steps": steps,
        "expected_tasks": {row["id"]: row["status"] for row in tasks},
    }
    reason = (
        f"HANDOVER of {plan['box']} at {plan['spot']} to one of {plan['to']}: {decision.reason}"
    )
    return {
        "decision": Decision.PATCH_DAG,
        "decision_reason": reason,
        "dag_patch": {"handover": patch},
        "supervisory_history": history,
    }, []


def handover_steps(plan: dict, robot: str) -> tuple[dict[str, str], list[dict]]:
    """({old key: renamed key}, the new steps in order)."""
    failed, load, unload, spot = plan["failed"], plan["load"], plan["unload"], plan["spot"]
    group, fresh = failed["affinity_group"], f"{failed['affinity_group']}~ho"
    go, put = f"{failed['step_key']}~ho", f"{unload['step_key']}~ho"
    fetch, take = f"{group}~ho_go", f"{group}~ho_load"
    level = {"required_shelf_levels": [plan["level"]]}
    handed = {"handed_from": robot}
    steps = [
        _step(go, "NAVIGATE_TO", spot, failed, group, failed["depends_on"], {}),
        _step(put, "WAIT_FOR_UNLOAD", spot, unload, group, [go], level),
        _step(fetch, "NAVIGATE_TO", spot, failed, fresh, [put], handed),
        _step(take, "WAIT_FOR_LOAD", spot, load, fresh, [fetch], {**level, **handed}),
        _step(
            failed["step_key"], "NAVIGATE_TO", failed["target_node"], failed, fresh, [take], handed
        ),
        _step(
            unload["step_key"],
            "WAIT_FOR_UNLOAD",
            unload["target_node"],
            unload,
            fresh,
            [failed["step_key"]],
            handed,
        ),
    ]
    renames = {key: f"{key}~handed" for key in (failed["step_key"], unload["step_key"])}
    return renames, steps


def _step(key, primitive, target, like: dict, group, depends_on, extra: dict) -> dict:
    params = {k: v for k, v in (like.get("params") or {}).items() if k not in OWN}
    return {
        "step_key": key,
        "primitive_type": primitive,
        "target_node": target,
        "required_capability": like["required_capability"],
        "affinity_group": group,
        "depends_on": list(depends_on),
        "params": {**params, **extra},
    }
