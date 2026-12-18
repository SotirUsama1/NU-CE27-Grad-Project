"""A robot whose goal is busy waits at the free wait spot nearest to that goal, not where it happens to stand (any
robot, any goal; docs/plans/PLAN.md, group 3). S10_sonnet_belt: husky1 waited 5 minutes for the dock at its shelf,
22 m away, then still had to drive there. It reserves only its way to the wait spot, as an execution of its own, so
the wait can end it the moment the goal is free."""

from __future__ import annotations

import asyncio
import logging
import math
import time
from dataclasses import dataclass, field

from tasks.parking.brake import set_park
from tasks.parking.spots import PARKED_M, choose_spot, wait_spots

logger = logging.getLogger(__name__)

GAIN_M = 3.0  # a wait spot must be this much nearer to the goal than the robot is, else it stays
RETRY_S = 5.0  # after a drive to the spot that did not get there (a route in use)


@dataclass
class Closer:
    """One robot's drive to a wait spot near its goal: ``parker.closer`` has it while it waits."""

    spot: str | None = None  # where it drives or stands: no other robot is sent there
    run: object = None
    task: asyncio.Task | None = None
    retry_at: float = field(default=0.0)


def spot_near(parker, robot: str, xy, other: str) -> str | None:
    """The free wait spot nearest to the goal ``xy`` that brings the robot GAIN_M nearer; never the one the robot on
    the goal (``other``) will leave for, or both would want the same place."""
    graph, poses = parker.d.topo_graph.ensure_loaded(), parker.poses()
    if robot not in poses:
        return None
    taken = parker.taken(robot)
    taken.add(choose_spot(graph, other, poses, [], taken, near=True))
    others = [p[:2] for r, p in poses.items() if r != robot]
    limit = math.dist(poses[robot][:2], xy) - GAIN_M
    free = {
        name: math.dist(at, xy)
        for name, at in wait_spots(graph, robot).items()
        if name not in taken and all(math.dist(p, at) > PARKED_M for p in others)
    }
    best = min(free, key=free.get, default=None)
    return best if best is not None and free[best] <= limit else None


def come_closer(parker, execution, xy, other: str) -> None:
    """Called while the goal is busy: starts the drive to the wait spot when there is a nearer one."""
    from tasks.dispatcher import TaskExecution  # the dispatcher imports this module

    mine = parker.closer.setdefault(execution.robot_id, Closer())
    if (mine.task and not mine.task.done()) or time.monotonic() < mine.retry_at:
        return
    spot = spot_near(parker, execution.robot_id, xy, other)
    if spot is not None:
        mine.run = TaskExecution("", execution.robot_id, None, deadline=execution.deadline)
        mine.spot, mine.task = spot, asyncio.create_task(_drive(parker, execution, mine, spot))


async def _drive(parker, execution, mine: Closer, spot: str) -> None:
    d, robot, run = parker.d, execution.robot_id, mine.run
    if getattr(execution, "initial_plan", None) is not None:
        execution.initial_plan.cancel()  # it starts where the robot no longer stands
        execution.initial_plan = None
    logger.info("%s waits nearer to its goal: drives to %s", robot, spot)
    arrived = False
    try:
        result = await d._navigate_reserved(run, spot)
        arrived = result.success
        if arrived:
            await d.db.update_robot_telemetry(robot, current_node=spot)
            logger.info("%s waits at %s", robot, spot)
    except Exception as exc:  # noqa: BLE001 - a corridor in use or a lost bridge: try again later
        logger.info("%s could not drive to %s: %s", robot, spot, exc)
    finally:
        execution.stopped = (
            run.stopped
        )  # a cancel asks the task's execution whether the robot stands
        if run.stopped:
            await d._release_stopped_execution(run)
        if arrived:
            await set_park(d.rosbridge_client, robot, True)
        if not arrived:
            mine.spot, mine.retry_at = None, time.monotonic() + RETRY_S


async def stop_closer(parker, robot: str) -> None:
    """The goal is free, or the wait is over: the drive to the wait spot ends where the robot is."""
    mine = parker.closer.get(robot)
    if mine is not None:
        if mine.task is not None:
            mine.run.cancel_requested.set()
            await asyncio.gather(mine.task, return_exceptions=True)
        parker.closer.pop(robot, None)
