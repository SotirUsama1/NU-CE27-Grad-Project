"""The other places a robot could bring the box it holds to (Part E): the open places (docks, home, zone centres) and
the nearest free shelf spots that fit the box and suit the robot. Only those the map has a way to, round every
saved blocked spot and the one ahead of the robot."""

from __future__ import annotations

import logging

from helpers.box_catalog import box_catalog, box_requirements
from stores.agents.handover_plan import HO, carried, fitting_spots
from stores.agents.interpretation.schema import TaskRequirements
from stores.agents.robot_match import robot_meets_requirements
from stores.redis.blocked_spots import closed_lines, offered_spot
from stores.topo.detours import shortest, start_node

logger = logging.getLogger(__name__)
OPEN_PLACES = ("dock", "home", "zone")
SHELVES = 3  # free shelf spots offered, nearest first


async def new_places(db, topo, redis, tasks: list, failure: dict, fleet: list, blocked: list):
    """(what the robot carries: handover_plan.carried, [{place, kind, metres, levels}] nearest first) or (None, [])."""
    held, why = carried(tasks, failure, await db.list_box_moves())
    if held is None:
        logger.info("No question for %s: %s", failure.get("robot_id"), why)
        return None, []
    if (
        HO in held["failed"]["step_key"]
    ):  # another robot fetches the box from this very spot (handover.py)
        return None, []
    me = next((r for r in fleet if r["id"] == failure["robot_id"]), None)
    if me is None or me.get("x") is None:
        return held, []
    xy, catalog = (me["x"], me["y"]), box_catalog()
    taken = {t["target_node"] for t in tasks if t["status"] in ("PENDING", "CLAIMED", "FAILED")}
    taken |= set(blocked)
    nodes = topo.ensure_loaded().nodes
    found = [
        {"place": name, "kind": node.get("label") or node["type"], "levels": []}
        for name, node in nodes.items()
        if node.get("type") in OPEN_PLACES and name not in taken
    ]
    free = [spot for spot in held["free"] if spot not in taken and spot in nodes]
    need, shelves = box_requirements([(held["box"], held["entry"])]), 0
    for spot in fitting_spots(held["box"], free, catalog, held["entry"], xy):
        level = catalog[spot]["shelf"]["level"]
        req = TaskRequirements.model_validate({**need, "required_shelf_levels": [level]})
        if shelves < SHELVES and robot_meets_requirements(me, "CARRY", req):
            found.append(
                {"place": spot, "kind": f"free shelf spot, level {level}", "levels": [level]}
            )
            shelves += 1
    closed = await closed_lines(redis) if redis is not None else set()
    ahead = await offered_spot(redis, failure) if redis is not None else None
    closed |= set(ahead[0]["lines"]) if ahead else set()
    start, reached = start_node(topo, *xy), []
    for place in found:
        way = shortest(topo, start, place["place"], closed)
        if way is not None:
            reached.append({**place, "metres": round(way[0])})
    return held, sorted(reached, key=lambda place: place["metres"])
