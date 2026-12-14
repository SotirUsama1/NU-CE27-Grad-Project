"""A robot that has finished leaves the spot it stands on for a wait spot (docs/plans/PLAN.md, group 3). S10:
jackal1 stayed on the dock after its check, and husky1 failed three drives there. The drive goes through the
dispatcher's reservations like a task's, and ends when the robot claims a task."""

from __future__ import annotations

import asyncio
import logging
import time

from tasks.parking.spots import HOLD_M, PARK_AFTER_S, choose_spot, node_near

logger = logging.getLogger(__name__)

TICK_S = 1.0


class Parker:
    def __init__(self, dispatcher):
        self.d = dispatcher
        self.idle_since: dict[str, float] = {}
        self.drives: dict[str, tuple] = {}  # robot -> (TaskExecution, asyncio.Task, wait spot)
        self.wanted: dict[str, str] = {}  # robot waiting for its goal -> the robot standing on it
        self._next = 0.0

    def poses(self) -> dict:
        return getattr(self.d.rosbridge_client, "poses", None) or {}

    async def tick(self, idle: list[dict]) -> None:
        """After a dispatch pass, with the robots still IDLE: start the drives to wait spots that are due. A robot
        leaves after PARK_AFTER_S idle, at once when another waits for its spot or a CLEAR_WAY names it, and stays
        when its own next drive goes where it stands."""
        now = time.monotonic()
        if now < self._next or not self.poses() or self.d.topo_graph is None:
            return
        self._next = now + TICK_S
        graph = self.d.topo_graph.ensure_loaded()
        ids = {robot["id"] for robot in idle}
        self.idle_since = {r: t for r, t in self.idle_since.items() if r in ids}
        requests = getattr(self.d.db, "clear_way_requests", None)
        asked = set(self.wanted.values()) | set(await requests() if requests else [])
        queued_targets = getattr(self.d.db, "queued_targets", None)
        for robot in sorted(ids - set(self.drives)):
            due = now - self.idle_since.setdefault(robot, now) >= PARK_AFTER_S
            if not (due or robot in asked):
                continue
            queued = await queued_targets(robot) if queued_targets else []
            pose = self.poses().get(robot)
            if robot not in asked and any(
                node_near(graph, t, pose or (1e9, 1e9), HOLD_M) for t in queued
            ):
                continue  # its next drive goes where it stands
            taken = {spot for _, _, spot in self.drives.values()}
            spot = choose_spot(graph, robot, self.poses(), queued, taken)
            if spot is not None:
                self._start(robot, spot)

    def _start(self, robot: str, spot: str) -> None:
        from tasks.dispatcher import TaskExecution  # the dispatcher imports this module

        execution = TaskExecution("", robot, None)

        async def drive():
            try:
                result = await self.d._navigate_reserved(execution, spot)
                if result.success and not execution.cancel_requested.is_set():
                    await self.d._release_stopped_execution(execution)
                    await self.d.db.update_robot_telemetry(robot, current_node=spot)
                    logger.info("%s parked at %s", robot, spot)
                elif not execution.cancel_requested.is_set():
                    logger.info("%s did not reach %s (status %s)", robot, spot, result.status)
            except Exception as exc:  # noqa: BLE001 - a corridor in use or a lost bridge: try again later
                logger.info("%s could not drive to %s: %s", robot, spot, exc)
            finally:
                if execution.stopped:
                    await self.d._release_stopped_execution(execution)
                if self.drives.get(robot, (None,))[0] is execution:
                    self.drives.pop(robot)
                self.idle_since[robot] = time.monotonic()

        logger.info("%s leaves for %s", robot, spot)
        self.drives[robot] = (execution, asyncio.create_task(drive()), spot)

    async def stop(self, robot: str) -> None:
        """The robot takes a task: its drive to a wait spot ends first."""
        entry = self.drives.pop(robot, None)
        if entry is not None:
            entry[0].cancel_requested.set()
            await asyncio.gather(entry[1], return_exceptions=True)
