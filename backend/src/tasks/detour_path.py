"""A detour's Nav2 path (Part C, for path_request.py): one path through its via points to the goal, checked.

The via points are map points, and the map is coarser than the floor: some sit where Nav2's costmap is blocked
(H12 2026-12-22: Nav2 could not plan to (4.58, 19.45), next to a rack; mir1 drove up x 7.6 there). When the path
through all of them fails, each leg is asked alone, the via points Nav2 cannot reach are dropped and the rest is
tried again. Fewer via points steer less, so the path is then checked against every saved blocked spot: one
that passes a spot is refused (the drive fails with that reason) rather than driven into it again.
"""

from __future__ import annotations

import itertools
import logging
import math
from dataclasses import replace

from stores.redis.blocked_spots import blocked_spots
from stores.ros.RosBridgeStore import GoalStatus, build_goal_pose

logger = logging.getLogger(__name__)
SPOT_CLEAR_M = 1.0  # a path point this close to a saved spot's centre goes through it
CLOSER_M = 0.25


def poses_of(points: list) -> list[dict]:
    """A pose on each point but the last, facing the next."""
    return [
        build_goal_pose(*p, yaw=math.atan2(n[1] - p[1], n[0] - p[0]))
        for p, n in itertools.pairwise(points)
    ]


def crossed(spots: list[dict], plan) -> list[str]:
    """The saved spots ``plan``'s path passes: it comes within SPOT_CLEAR_M of one, and closer than it starts by
    CLOSER_M. The robot that met the spot stands about 1 m from it (spot_lines.AHEAD_M), so the start of every path
    it plans is that near (H12 run 5, 2026-12-22: every way was refused for that)."""
    points = [p["pose"]["position"] for p in (plan.values.get("path") or {}).get("poses", [])]
    out = []
    for spot in spots:
        far = [math.hypot(p["x"] - spot["x"], p["y"] - spot["y"]) for p in points]
        if far and min(far) < min(SPOT_CLEAR_M, far[0] - CLOSER_M):
            out.append(spot["name"])
    return out


def path_points(plan, every_m: float = 3.0) -> list[list[float]]:
    """Points of Nav2's path every_m apart, its end left out: what the no-progress check measures a detour along
    (drive_distance.ViaDistance, as detour["track"]). Not the map's via points: Nav2 drops those it cannot reach, the robot never
    passes them, and a detour driving 42.5 m in 120 s counted as no progress (H12 west block, 2026-12-23)."""
    points, last = [], None
    for pose in (plan.values.get("path") or {}).get("poses", [])[:-1]:
        xy = [pose["pose"]["position"]["x"], pose["pose"]["position"]["y"]]
        if last is None or math.dist(xy, last) >= every_m:
            points.append(xy)
            last = xy
    return points


async def detour_path(ask, redis, via: list, xy, goal: dict, spots: tuple = ()):
    """``ask(name, args)`` is a Nav2 path action; the through-poses plan, or why there is none. ``spots``: more
    spots to keep off besides the saved ones (an offer is checked before its spot is saved)."""
    plan = await ask("compute_path_through_poses", {"goals": [*poses_of([*via, list(xy)]), goal]})
    if not plan.success and via:
        kept, start = [], None
        for point in via:
            args = {"goal": build_goal_pose(*point)}
            if start is not None:
                args.update(start=build_goal_pose(*start), use_start=True)
            if (await ask("compute_path_to_pose", args)).success:
                kept.append(point)
                start = point
        if kept != via:
            logger.info(
                "Detour: Nav2 cannot reach %d of its %d via points; without them",
                len(via) - len(kept),
                len(via),
            )
            plan = await ask(
                "compute_path_through_poses", {"goals": [*poses_of([*kept, list(xy)]), goal]}
            )
    saved = await blocked_spots(redis) if redis is not None else []
    if plan.success and (through := crossed([*saved, *spots], plan)):
        why = f"the detour's path passes the blocked spot {', '.join(through)}"
        logger.warning("Detour refused: %s", why)
        return replace(plan, status=GoalStatus.STATUS_ABORTED, success=False, values={"error": why})
    return plan
