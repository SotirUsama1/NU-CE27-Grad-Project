"""Who takes a task, and the topo segment a robot reserves for it (split out of dispatcher.py).

docs/plans/PLAN.md #13: idle robots used to take work in name order, so in S9b (2026-12-14) jackal1, the only
scout, took a box while mir1, a carrier nearer to it, stood idle. Now a task that starts a new affinity group
(its box or inspection has no robot yet) goes to the eligible idle robot with the shortest route; the fleet's only
scout pays SCOUT_CARRY_PENALTY_M for a carry. A robot passes such a task over for at most PASS_OVER_S, then
takes it anyway (the better robot may be unable to claim it: holding a box, say).
"""

from __future__ import annotations

import math
import time

from stores.agents.interpretation.schema import TaskRequirements
from stores.agents.robot_match import robot_meets_requirements
from tasks.handed_back import handed_from, other_carrier

SCOUT_CARRY_PENALTY_M = 50.0
HANDED_PENALTY_M = (
    1000.0  # the robot that handed a box over (HANDOVER, params.handed_from) lets another take it
)
PASS_OVER_S = 15.0
SCOUT, CARRY = "INSPECT", "CARRY"


def plan_segment(graph, source, target, excluded) -> tuple[list[str], str, int] | None:
    """Edge lock keys from ``source`` to ``target`` and the target's junction capacity; None when the segment
    cannot be planned (unknown or unreachable target, unlocalized source, no graph)."""
    if target is None or source is None:
        return None
    capacity = 2
    if graph is not None and target in graph.nodes:
        capacity = int(graph.nodes[target].get("capacity", 2))
    if source == target:  # already at the destination: reserve its node capacity only
        return [], target, capacity
    if graph is None or source not in graph.nodes or target not in graph.nodes:
        return None
    try:
        edges = graph.path_edges(source, target, excluded_edges=excluded)
    except (ValueError, KeyError):
        return None
    return [edge["key"] for edge in edges], target, capacity


def route_cost(graph, source, target, excluded) -> float:
    if source == target:
        return 0.0
    try:
        return float(graph.dijkstra(source, target, excluded)[0])
    except (ValueError, KeyError, TypeError, AttributeError):
        return math.inf


class Chooser:
    def __init__(self) -> None:
        self._first_seen: dict[str, float] = {}  # task id -> when a robot first passed it over

    def cost(self, graph, robot: dict, task: dict, scouts: set[str], excluded) -> float:
        cost = route_cost(graph, robot.get("current_node"), task.get("target_node"), excluded)
        if task.get("required_capability") == CARRY and scouts == {robot["id"]}:
            cost += SCOUT_CARRY_PENALTY_M
        if (task.get("params") or {}).get("handed_from") == robot["id"]:
            cost += HANDED_PENALTY_M
        return cost

    async def better_robot(self, db, graph, robot: dict, task: dict, excluded) -> str | None:
        """Another idle robot that should take ``task``, which ``robot`` just claimed; None: keep it."""
        group = task.get("affinity_group")
        if graph is None or not task.get("step_key") or not group:
            return None
        rows = await db.list_mission_tasks(task["mission_id"])
        if any(
            row["affinity_group"] == group
            and row["id"] != task["id"]
            and row["status"] in ("CLAIMED", "COMPLETED")
            for row in rows
        ):
            return None  # the group has its robot already (affinity)
        first = self._first_seen.setdefault(task["id"], time.monotonic())
        handed = handed_from(
            robot, task
        )  # it never takes it back while another carrier can (handed_back.py)
        if time.monotonic() - first > PASS_OVER_S and not handed:
            return None
        scouts = {r["id"] for r in await db.list_all_robots() if SCOUT in (r["capabilities"] or [])}
        try:
            need = TaskRequirements.model_validate(task.get("params") or {})
        except ValueError:
            return None
        best = (self.cost(graph, robot, task, scouts, excluded), robot["id"])
        for other in await db.list_idle_robots():
            if other["id"] == robot["id"] or not robot_meets_requirements(
                other, task.get("required_capability"), need
            ):
                continue
            best = min(best, (self.cost(graph, other, task, scouts, excluded), other["id"]))
        if best[1] == robot["id"]:
            return await other_carrier(db, robot, task, need) if handed else None
        return best[1]
