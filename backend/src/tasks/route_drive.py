"""One drive along a reserved route (S10c of 2026-12-15, two waits of husky1 that were not its own):
- the route is freed behind the robot: mir1 left the dock for its wait spot 25 m away and held the dock, which its
  route started on, until it had parked; husky1's route was refused for two minutes with the dock empty;
- a drive to a dock or a wait spot ends when the robot stands on it, whatever it faces: mir1 reached the dock in
  10 s, then shuffled 62 s to face the way it came from. A put on the floor and a wait need no heading."""

from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import replace

from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from tasks.route_progress import kept_from, points_of, progress

logger = logging.getLogger(__name__)

TICK_S = 0.2
FREE_EVERY = 10  # ticks between two looks at what is behind the robot
ON_GOAL_M = 0.25  # the planner's goal tolerance
ANY_HEADING = ("dock", "wait")  # node types


class RouteDrive:
    def __init__(self, dispatcher, execution, target: str, xy, path: dict):
        self.d, self.lease, self.robot = dispatcher, execution.lease, execution.robot_id
        self.cancel, self.xy, self.path = execution.cancel_requested, xy, path
        node = dispatcher.topo_graph.ensure_loaded().nodes.get(target, {}) if self._poses() else {}
        self.any_heading = node.get("type") in ANY_HEADING
        self.stop, self.on_goal, self.dropped = asyncio.Event(), False, ([], ())

    def _poses(self) -> dict:
        return getattr(self.d.rosbridge_client, "poses", None) or {}

    async def run(self, timeout: float) -> NavigationResult:
        goal = {"controller_id": "FollowPath", "goal_checker_id": "general_goal_checker"}
        action = ("follow_path", "FollowPath", {"path": self.path, **goal})
        if self.cancel.is_set():
            self.stop.set()
        helpers = [asyncio.create_task(self._forward_cancel()), asyncio.create_task(self._watch())]
        try:
            bridge = self.d.rosbridge_client
            result = await bridge.path_action(self.robot, *action, timeout, self.stop, self.lease)
        finally:
            for helper in helpers:
                helper.cancel()
            await asyncio.gather(*helpers, return_exceptions=True)
            await self._release_dropped()
        if (
            self.on_goal
            and not self.cancel.is_set()
            and result.status == GoalStatus.STATUS_CANCELED
        ):
            return replace(result, status=GoalStatus.STATUS_SUCCEEDED, success=True)
        return result

    async def _forward_cancel(self) -> None:
        await self.cancel.wait()
        self.stop.set()

    async def _watch(self) -> None:
        points, at, tick = points_of(self.path), 0, 0
        while points:
            await asyncio.sleep(TICK_S)
            tick, pose = tick + 1, self._poses().get(self.robot)
            if pose is None:
                continue
            if self.any_heading and math.dist(pose[:2], self.xy) <= ON_GOAL_M:
                self.on_goal = True
                self.stop.set()
                return
            at = progress(points, at, pose)
            if tick % FREE_EVERY == 0:
                try:
                    await self._free_behind(kept_from(points, at))
                except Exception as exc:  # noqa: BLE001 - freed at the end of the drive instead
                    logger.warning("%s: route behind it not freed: %r", self.robot, exc)

    async def _free_behind(self, first: int) -> None:
        """Two steps, a look apart: off the lease first, so no renewal under way still asks for a freed key."""
        await self._release_dropped()
        rest = {**self.path, "poses": self.path["poses"][first:]}
        keys, junctions = await asyncio.to_thread(self.d._path_reservations.segments, rest, self.xy)
        lease, keep = self.lease, set(keys)
        edges = [k for k in lease.edge_keys if k not in keep]
        nodes = tuple(
            j for j in lease.via_junctions if j not in junctions and j != lease.junction_node
        )
        self.dropped = (edges, nodes)
        lease.edge_keys = [k for k in lease.edge_keys if k in keep]
        lease.via_junctions = tuple(j for j in lease.via_junctions if j not in nodes)

    async def _release_dropped(self) -> None:
        (edges, nodes), self.dropped = self.dropped, ([], ())
        if edges or nodes:
            try:
                await self.d.redis.release_segment_lock(self.robot, edges, None, nodes)
            except Exception as exc:  # noqa: BLE001 - they lapse by themselves, nothing renews them
                logger.warning("%s: keys behind it not released: %r", self.robot, exc)
