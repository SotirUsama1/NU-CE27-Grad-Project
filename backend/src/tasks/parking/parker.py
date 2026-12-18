"""A robot that has finished leaves the spot it stands on for a wait spot (docs/plans/PLAN.md, group 3). S10:
jackal1 stayed on the dock after its check, and husky1 failed three drives there. The drive goes through the
dispatcher's reservations like a task's, and ends when the robot claims a task."""

from __future__ import annotations

import asyncio
import logging
import time

from tasks.parking.brake import set_park
from tasks.parking.closer import Closer
from tasks.parking.park_drive import drive_to_spot
from tasks.parking.spots import HOLD_M, PARK_AFTER_S, choose_spot, node_near

logger = logging.getLogger(__name__)

TICK_S = 1.0


class Parker:
    def __init__(self, dispatcher):
        self.d = dispatcher
        self.idle_since: dict[str, float] = {}
        self.drives: dict[str, tuple] = {}  # robot -> (TaskExecution, asyncio.Task, wait spot)
        self.wanted: dict[str, str] = {}  # robot waiting for its goal -> the robot standing on it
        self.retry_at: dict[
            str, float
        ] = {}  # robot -> when its next drive to a wait spot may start
        self.parked: set[str] = set()  # idle robots parked (brake.py) since they last drove
        self.asked_until: dict[
            str, float
        ] = {}  # robot on another's route -> asked to leave until then
        self.blocked_since: dict[
            tuple[str, str], float
        ] = {}  # (robot, robot on its route) -> since
        self.closer: dict[str, Closer] = {}  # robot waiting for its goal -> its wait near it
        self._next = 0.0

    def taken(self, robot: str) -> set:
        """The wait spots the other robots drive to or wait at."""
        spots = {r: entry[2] for r, entry in self.drives.items()}
        spots |= {r: mine.spot for r, mine in self.closer.items()}
        return {spot for r, spot in spots.items() if r != robot}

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
        self.parked &= (
            ids  # a robot that took a task drives released, and is parked again when idle
        )
        for robot in sorted(ids - self.parked - set(self.drives)):
            # stops the MiR circling while it waits; not confirmed: asked again at a later tick
            if await set_park(self.d.rosbridge_client, robot, True):
                self.parked.add(robot)
        requests = getattr(self.d.db, "clear_way_requests", None)
        asked = set(self.wanted.values()) | set(await requests() if requests else [])
        asked |= {robot for robot, until in self.asked_until.items() if now < until}
        queued_targets = getattr(self.d.db, "queued_targets", None)
        for robot in sorted(ids - set(self.drives)):
            due = now - self.idle_since.setdefault(robot, now) >= PARK_AFTER_S
            if not (due or robot in asked) or now < self.retry_at.get(robot, 0.0):
                continue
            queued = await queued_targets(robot) if queued_targets else []
            pose = self.poses().get(robot)
            if robot not in asked and any(
                node_near(graph, t, pose or (1e9, 1e9), HOLD_M) for t in queued
            ):
                continue  # its next drive goes where it stands
            spot = choose_spot(
                graph, robot, self.poses(), queued, self.taken(robot), near=robot in asked
            )
            if spot is not None:
                self._start(robot, spot)

    def _start(self, robot: str, spot: str) -> None:
        drive_to_spot(self, robot, spot)

    async def stop(self, robot: str) -> None:
        """The robot takes a task: its drive to a wait spot ends first."""
        entry = self.drives.pop(robot, None)
        if entry is not None:
            entry[0].cancel_requested.set()
            await asyncio.gather(entry[1], return_exceptions=True)
