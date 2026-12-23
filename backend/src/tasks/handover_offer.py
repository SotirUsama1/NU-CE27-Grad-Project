"""values.handover of a failed drive (Part D): where this robot would put its box, and which robots could finish the
delivery from there, when a HANDOVER is possible (stores/agents/handover_plan.py, the same check the decision makes).
Not given when it is not: the supervisor is told nothing it cannot choose."""

from __future__ import annotations

import logging

from stores.agents.handover_plan import handover_plan
from tasks.handover_reach import reaching

logger = logging.getLogger(__name__)


async def add_handover(dispatcher, robot: str, task: dict, failure: dict) -> None:
    db = dispatcher.db
    if task.get("primitive_type") != "NAVIGATE_TO" or not task.get("mission_id"):
        return
    if not all(
        hasattr(db, name) for name in ("list_mission_tasks", "list_box_moves", "list_all_robots")
    ):
        return
    try:
        tasks = await db.list_mission_tasks(task["mission_id"])
        pose = (getattr(dispatcher.rosbridge_client, "poses", None) or {}).get(robot)
        xy = (pose[0], pose[1]) if pose else None
        asked = {"robot_id": robot, "task_id": task["id"]}
        fleet, moves = await db.list_all_robots(), await db.list_box_moves()
        plan, _ = handover_plan(tasks, asked, fleet, moves, xy)
    except Exception:  # no handover offer: the supervisor decides without it
        logger.exception("No handover offer for %s", robot)
        return
    if plan is not None:
        goal = plan["unload"].get("target_node") or task.get("target_node")
        to = await reaching(dispatcher, plan["to"], plan["spot"], goal, failure)
        if not to:
            logger.info(
                "No handover for %s: none of %s can drive from %s to %s",
                robot,
                plan["to"],
                plan["spot"],
                goal,
            )
            return
        offer = {"box": plan["box"], "spot": plan["spot"], "to": to}
        failure["values"] = {**(failure.get("values") or {}), "handover": offer}
        logger.info("Handover for %s: %s", robot, offer)
