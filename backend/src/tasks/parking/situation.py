"""What a robot whose drive failed has around it: ``values.seen`` for the supervisor (docs/plans/PLAN.md, group 3).
S9c / S10: the supervisor saw only "Navigation failed (status=6)" and answered RETRY while another robot stood
on the goal."""

from __future__ import annotations

import math

from helpers.live_state import replay
from tasks.parking.spots import HOLD_M

NEAR_M = 4.0  # robots this close to the robot or to its goal are reported


async def seen(dispatcher, robot: str, target: str | None) -> dict | None:
    """{me: {at, goal, goal_m, traffic}, robots: [{id, at, status, doing, holding, from_me_m, from_goal_m,
    on_goal, traffic}]}, nearest to the goal first; None without live poses."""
    bridge, db = dispatcher.rosbridge_client, dispatcher.db
    poses = getattr(bridge, "poses", None) or {}
    if robot not in poses:
        return None
    goal = bridge.node_xy(target) if target and hasattr(bridge, "node_xy") else None
    traffic = getattr(bridge, "traffic", {})
    status = {row["id"]: row.get("status") for row in await db.list_all_robots()}
    steps = await db.claimed_steps() if hasattr(db, "claimed_steps") else {}
    held = replay(await db.list_box_moves()).held if hasattr(db, "list_box_moves") else {}
    me = poses[robot]

    def far(pose) -> float | None:
        return round(math.dist(pose[:2], goal), 2) if goal else None

    robots = []
    for other, pose in poses.items():
        from_me, from_goal = math.dist(me[:2], pose[:2]), far(pose)
        if other == robot or (from_me > NEAR_M and (from_goal is None or from_goal > NEAR_M)):
            continue
        robots.append(
            {
                "id": other,
                "at": [round(pose[0], 2), round(pose[1], 2)],
                "status": status.get(other),
                "doing": steps.get(other, "nothing"),
                "holding": held.get(other, []),
                "from_me_m": round(from_me, 2),
                "from_goal_m": from_goal,
                "on_goal": from_goal is not None and from_goal <= HOLD_M,
                "traffic": traffic.get(other),
            }
        )
    robots.sort(key=lambda row: (row["from_goal_m"] is None, row["from_goal_m"], row["from_me_m"]))
    at = [round(me[0], 2), round(me[1], 2)]
    return {
        "me": {"at": at, "goal": target, "goal_m": far(me), "traffic": traffic.get(robot)},
        "robots": robots,
    }


async def add_seen(dispatcher, robot: str, task: dict, failure: dict) -> None:
    """A failed drive's failure gets ``values.seen``."""
    if task.get("primitive_type") == "NAVIGATE_TO":
        report = await seen(dispatcher, robot, task.get("target_node"))
        if report is not None:
            failure["values"] = {**(failure.get("values") or {}), "seen": report}
        if cleared := (task.get("params") or {}).get("clear_ways"):  # CLEAR_WAYs this step had
            failure["values"] = {**(failure.get("values") or {}), "clear_ways": cleared}
