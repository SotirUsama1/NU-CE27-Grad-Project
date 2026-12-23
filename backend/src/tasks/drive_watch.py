"""The no-progress clock of one task drive (drive_progress.py explains the rule and its numbers)."""

from __future__ import annotations

import asyncio
import math
import time

from helpers.config import get_settings
from tasks.detour_registry import detour_of
from tasks.drive_distance import GoalDistance, ViaDistance

LOOK_S = 1.0


async def watch_progress(dispatcher, execution, target: str, stop, report: dict) -> None:
    """Fills ``report`` and calls ``stop.stall()`` when the drive got no closer or waited too long."""
    settings, bridge, robot = get_settings(), dispatcher.rosbridge_client, execution.robot_id
    topo = dispatcher.topo_graph.ensure_loaded() if dispatcher.topo_graph is not None else None
    if topo is None or target not in topo.nodes:
        return  # no map distance: the drive goes on as before
    straight = distance = await asyncio.to_thread(GoalDistance, topo, target)
    best = since = start = last = following = None
    waited = driven = 0.0
    goal = (topo.nodes[target]["x"], topo.nodes[target]["y"])
    while True:
        await asyncio.sleep(LOOK_S)
        pose = (getattr(bridge, "poses", None) or {}).get(robot)
        if pose is None or (start is None and execution.lease is None):
            continue  # no route yet: waiting for the goal, or planning
        if (
            detour := detour_of(execution)
        ) is not following:  # along a detour's via points (Part C)
            following, best = detour, None
            distance = (
                ViaDistance(detour.get("track") or detour["via"], goal) if detour else straight
            )
        now, left = time.monotonic(), distance.left(pose[:2])
        if start is None:
            start, since, last = now, now, pose[:2]
        if best is None:
            best, since = left, now
        driven, last = driven + math.dist(last, pose[:2]), pose[:2]
        traffic = str((getattr(bridge, "traffic", None) or {}).get(robot) or "GO").split(" ")[0]
        if traffic != "GO":  # STOP / YIELD: waiting for another robot
            waited, since = waited + LOOK_S, since + LOOK_S
        if left < best - settings.NAV_NO_PROGRESS_M:
            best, since = left, now
        if now - since >= settings.NAV_NO_PROGRESS_S or waited > settings.NAV_WAIT_LIMIT_S:
            why = (
                f"waited {waited:.0f} s for other robots"
                if waited > settings.NAV_WAIT_LIMIT_S
                else f"got no closer for {now - since:.0f} s"
            )
            report.update(
                stuck_s=round(now - since),
                waited_s=round(waited),
                driven_m=round(driven, 1),
                left_m=round(left, 1),
                at=[round(v, 2) for v in pose[:2]],
                reason=f"{robot} {why} on its way to {target}: drove {driven:.1f} m in "
                f"{now - start:.0f} s, still {left:.1f} m away along the map",
            )
            stop.stall()
            return
