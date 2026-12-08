"""Event-driven task dispatcher for the CyberScape orchestrator.

Claims work for IDLE robots. Each physical move reserves the Nav2 path
in Redis before sending it to the controller. Without a ROS connection,
the standalone graph allocator can be exercised independently of motion.

Triggers:
  * Pub/Sub messages on ``cyberscape:mission:new``      (new mission parsed),
                        ``cyberscape:robot:idle``       (robot became IDLE),
                        ``cyberscape:segment:released`` (corridor freed).
  * Fallback sweep every ``DISPATCH_SWEEP_INTERVAL_S`` (7 s).

If segment locks cannot be acquired (corridor busy / quarantined), the task
is reverted to PENDING with the robot pin cleared so another attempt (this
or a later sweep) can retry it.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field
from uuid import uuid4

from helpers.config import get_settings
from models import Database
from stores.redis.RedisStore import (
    CHANNEL_MISSION_NEW,
    CHANNEL_ROBOT_IDLE,
    CHANNEL_SEGMENT_RELEASED,
    RedisStore,
)
from stores.ros.RosBridgeStore import GoalStatus, NavigationResult, SegmentLease, build_goal_pose
from stores.topo.path_reservations import PathReservations

logger = logging.getLogger(__name__)

NAVIGATION_TIMEOUT_S = 600.0

CHANNELS = (CHANNEL_MISSION_NEW, CHANNEL_ROBOT_IDLE, CHANNEL_SEGMENT_RELEASED)


class CorridorBusy(Exception):
    """The computed physical path conflicts with an existing reservation."""


@dataclass
class TaskExecution:
    mission_id: str
    robot_id: str
    lease: SegmentLease | None
    cancel_requested: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    stopped: bool = True
    initial_plan: asyncio.Task[NavigationResult] | None = None
    deadline: float = field(default_factory=lambda: time.monotonic() + NAVIGATION_TIMEOUT_S)


class Dispatcher:
    """Claims and dispatches tasks to IDLE robots with segment locking."""

    def __init__(
        self,
        db: Database,
        redis_client: RedisStore,
        topo_graph=None,
        sweep_interval: float | None = None,
        excluded_edges: set[str] | None = None,
        rosbridge_client=None,
    ) -> None:
        self.db = db
        self.redis = redis_client
        self.topo_graph = topo_graph
        self.rosbridge_client = rosbridge_client
        self.sweep_interval = (
            sweep_interval
            if sweep_interval is not None
            else get_settings().DISPATCH_SWEEP_INTERVAL_S
        )
        self.retry_cooldown_s = get_settings().DISPATCH_RETRY_COOLDOWN_S
        # Edge lock keys excluded from routing (wired to the heartbeat
        # monitor's quarantine set by the application in main.py).
        self.excluded_edges: set[str] = excluded_edges if excluded_edges is not None else set()
        self.stats = {"dispatched": 0, "blocked": 0, "unroutable": 0}
        self._stopping = asyncio.Event()
        self._sweep_task: asyncio.Task | None = None
        self._pubsub_task: asyncio.Task | None = None
        self._dispatching = False
        self._rerun_requested = False
        self._deferred_until: dict[str, float] = {}
        self._path_reservations: PathReservations | None = None
        self._assignments = asyncio.Lock()
        self._executions: dict[str, TaskExecution] = {}
        self._cancellations: dict[str, asyncio.Task] = {}

    # ------------------------------------------------------------------
    # Dispatching
    # ------------------------------------------------------------------

    async def dispatch_once(self) -> int:
        """One dispatch pass over all IDLE robots.

        Returns the number of robots that were dispatched (locked a
        segment and set BUSY). Coalesces concurrent calls so triggers are
        never dropped.
        """
        if self._dispatching:
            self._rerun_requested = True
            return 0
        self._dispatching = True
        dispatched_total = 0
        try:
            while True:
                self._rerun_requested = False
                async with self._assignments:
                    dispatched = await self._dispatch_inner()
                dispatched_total += dispatched
                if not self._rerun_requested or self._stopping.is_set():
                    break
            return dispatched_total
        finally:
            self._dispatching = False

    async def _dispatch_inner(self) -> int:
        now = time.monotonic()
        self._deferred_until = {
            task_id: deadline
            for task_id, deadline in self._deferred_until.items()
            if deadline > now
        }
        blocked = set(self._deferred_until)
        dispatched = 0
        for robot in await self.db.list_idle_robots():
            if await self._dispatch_robot(robot, blocked):
                dispatched += 1
        return dispatched

    async def _dispatch_robot(self, robot: dict, blocked: set[str]) -> bool:
        robot_id = robot["id"]
        source = robot.get("current_node")
        unroutable: set[str] = set()
        while not self._stopping.is_set():
            task = await self.db.claim_next_task(robot_id, sorted(blocked | unroutable))
            if task is None:
                return False

            task_id = task["id"]
            if task["primitive_type"] != "NAVIGATE_TO":
                await self._start_execution(robot_id, task, None, source)
                return True

            if self.rosbridge_client is not None and not self.rosbridge_client.connected:
                await self.db.unclaim_task(task_id)
                unroutable.add(task_id)
                continue

            if self.rosbridge_client is not None:
                # The planner runs outside the candidate-selection lock. Each robot
                # can plan independently and a slow Nav2 server cannot block peers.
                await self._start_execution(robot_id, task, None, source)
                return True

            route = self._plan_segment(source, task.get("target_node"))
            if route is None:
                await self.db.unclaim_task(task_id)
                self.stats["unroutable"] += 1
                unroutable.add(task_id)
                continue

            edges, junction, capacity = route
            try:
                acquired = await self.redis.acquire_segment_lock(
                    robot_id,
                    edges,
                    junction,
                    ttl=get_settings().SEGMENT_LOCK_TTL_S,
                    junction_capacity=capacity,
                )
            except Exception:
                await self.db.unclaim_task(task_id)
                logger.exception("Error reserving corridor for %s on task %s", robot_id, task_id)
                return False

            if acquired:
                lease = SegmentLease(robot_id, edges, junction)
                try:
                    await self._start_execution(robot_id, task, lease, source)
                except Exception:
                    await self._release_segment(robot_id, edges, junction)
                    await self.db.unclaim_task(task_id)
                    raise
                logger.info(
                    "Dispatched %s -> task %s (%d edges, junction %s)",
                    robot_id,
                    task_id,
                    len(edges),
                    junction,
                )
                return True

            await self.db.unclaim_task(task_id)
            blocked.add(task_id)
            self._deferred_until[task_id] = time.monotonic() + self.retry_cooldown_s
            self.stats["blocked"] += 1
            logger.info(
                "Segment locks blocked for %s on task %s; reverted to PENDING", robot_id, task_id
            )

        return False

    async def _start_execution(self, robot_id, task, lease, source, *, execution=None) -> None:
        if execution is None:
            await self.db.set_robot_status(robot_id, "BUSY")
            execution = TaskExecution(task["mission_id"], robot_id, lease)
        self.stats["dispatched"] += 1
        task_id = task["id"]
        self._executions[task_id] = execution
        if lease is not None and self.rosbridge_client is None:
            return

        async def run():
            try:
                await self._execute_claimed_task(
                    robot_id,
                    task,
                    lease.edge_keys if lease else [],
                    lease.junction_node if lease else None,
                    source,
                    execution,
                )
            finally:
                if execution.initial_plan is not None:
                    execution.initial_plan.cancel()
                    await asyncio.gather(execution.initial_plan, return_exceptions=True)
                if (
                    not execution.cancel_requested.is_set()
                    and self._executions.get(task_id) is execution
                ):
                    self._executions.pop(task_id, None)

        execution.task = asyncio.create_task(run())

    async def cancel_mission(self, mission_id: str) -> str | None:
        """Close a queued mission or wait briefly for an active goal to stop."""
        async with self._assignments:
            pending = self._cancellations.get(mission_id)
            if pending is None:
                status, active = await self.db.begin_mission_cancellation(mission_id)
                if status != "CANCELING":
                    return status
                executions = {
                    task_id: run
                    for task_id, run in self._executions.items()
                    if run.mission_id == mission_id
                    and (run.task is not None or any(row["id"] == task_id for row in active))
                }
                if any(
                    row["status"] == "CLAIMED" and row["id"] not in executions for row in active
                ):
                    logger.warning("No local executor to confirm stop for mission %s", mission_id)
                    return "CANCELING"
                for run in executions.values():
                    run.cancel_requested.set()
                robots = sorted(
                    {row["assigned_robot_id"] for row in active}
                    | {run.robot_id for run in executions.values()}
                )
                pending = asyncio.create_task(
                    self._finish_cancellation(mission_id, executions, robots)
                )
                self._cancellations[mission_id] = pending

        done, _ = await asyncio.wait({pending}, timeout=5)
        return pending.result() if done else "CANCELING"

    async def _finish_cancellation(
        self, mission_id: str, executions: dict[str, TaskExecution], robots: list[str]
    ) -> str:
        try:
            await asyncio.gather(
                *(run.task for run in executions.values() if run.task is not None),
                return_exceptions=True,
            )
            if any(not run.stopped for run in executions.values()):
                logger.warning("Nav2 stop unconfirmed for mission %s", mission_id)
                return "CANCELING"
            for run in executions.values():
                if run.lease is not None and not await self._release_segment(
                    run.robot_id,
                    run.lease.edge_keys,
                    run.lease.junction_node,
                    run.lease.via_junctions,
                ):
                    return "CANCELING"
            released = await self.db.finish_mission_cancellation(mission_id, robots)
            for task_id in executions:
                self._executions.pop(task_id, None)
            for robot_id in released:
                try:
                    await self.redis.publish_robot_idle(robot_id)
                except Exception:
                    logger.exception("Could not announce IDLE for %s", robot_id)
            return "CANCELED"
        except Exception:
            logger.exception("Could not finish cancellation for mission %s", mission_id)
            return "CANCELING"
        finally:
            self._cancellations.pop(mission_id, None)

    def _plan_segment(
        self, source: str | None, target: str | None
    ) -> tuple[list[str], str, int] | None:
        """Plan one segment: edge lock keys + destination junction capacity.

        Returns ``None`` when the segment cannot be planned (unknown or
        unreachable target, unlocalized source, no graph available).
        """
        if target is None or source is None:
            return None

        graph = self.topo_graph.ensure_loaded() if self.topo_graph is not None else None
        capacity = 2
        if graph is not None and target in graph.nodes:
            capacity = int(graph.nodes[target].get("capacity", 2))

        if source == target:
            # Already at the destination: reserve its node capacity only.
            return [], target, capacity

        if graph is None or source not in graph.nodes or target not in graph.nodes:
            return None

        try:
            edges = graph.path_edges(source, target, excluded_edges=self.excluded_edges)
        except (ValueError, KeyError):
            return None
        return [edge["key"] for edge in edges], target, capacity

    # ------------------------------------------------------------------
    # Background loops
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Start the Pub/Sub listener and the fallback sweep task."""
        self._stopping.clear()
        self._pubsub_task = asyncio.create_task(self._pubsub_loop())
        self._sweep_task = asyncio.create_task(self._sweep_loop())

    async def stop(self) -> None:
        """Stop both background tasks."""
        self._stopping.set()
        tasks = [t for t in (self._sweep_task, self._pubsub_task) if t is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._sweep_task = None
        self._pubsub_task = None

    async def _sweep_loop(self) -> None:
        while not self._stopping.is_set():
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=self.sweep_interval)
                break  # stopping set
            except (asyncio.TimeoutError, TimeoutError):  # noqa: UP041 - distinct on py3.10
                pass
            try:
                await self.dispatch_once()
            except Exception:  # pragma: no cover - keep the dispatcher alive
                logger.exception("Dispatcher sweep failed")

    async def _pubsub_loop(self) -> None:
        redis = self.redis.redis
        if redis is None:
            logger.warning("Dispatcher Pub/Sub unavailable: Redis not connected")
            return
        async with contextlib.aclosing(redis.pubsub()) as pubsub:
            await pubsub.subscribe(*CHANNELS)
            async for message in pubsub.listen():
                if self._stopping.is_set():
                    return
                if message.get("type") != "message":
                    continue
                if message.get("channel") in (
                    CHANNEL_SEGMENT_RELEASED,
                    CHANNEL_SEGMENT_RELEASED.encode(),
                ):
                    self._deferred_until.clear()
                try:
                    await self.dispatch_once()
                except Exception:  # pragma: no cover
                    logger.exception("Dispatcher trigger failed")

    async def _execute_claimed_task(
        self,
        robot_id: str,
        task: dict,
        edge_keys: list[str],
        junction_node: str | None,
        source_node: str | None,
        execution: TaskExecution | None = None,
    ) -> None:
        task_id = task["id"]
        mission_id = task["mission_id"]
        failure = None
        cancel = execution.cancel_requested if execution is not None else asyncio.Event()
        if cancel.is_set():
            return
        try:
            result = await self._run_primitive(
                robot_id,
                task,
                SegmentLease(robot_id, edge_keys, junction_node) if junction_node else None,
                source_node,
                execution,
            )
            if result is not None and not result.success:
                reason = "Navigation timed out" if result.timed_out else "Navigation failed"
                if result.action == "inspect_zone":
                    reason = result.values["reason"]
                failure = {
                    "status": result.status
                    if result.status is not None
                    else GoalStatus.STATUS_UNKNOWN,
                    "timed_out": result.timed_out,
                    "goal_id": result.goal_id,
                    "node_id": task.get("target_node"),
                    "values": result.values,
                    "reason": reason,
                }
        except CorridorBusy:
            if cancel.is_set():
                return
            # No controller goal was sent. Wake dispatch immediately for another
            # candidate; the short cooldown applies only to this rejected task.
            self._deferred_until[task_id] = time.monotonic() + self.retry_cooldown_s
            self.stats["blocked"] += 1
            logger.info("Physical route blocked for %s on task %s", robot_id, task_id)
            try:
                await self._handoff_blocked_task(robot_id, task, source_node, cancel)
                return
            except Exception as exc:
                logger.exception("Could not transfer blocked task %s", task_id)
                failure = {
                    "status": GoalStatus.STATUS_UNKNOWN,
                    "timed_out": False,
                    "reason": str(exc),
                }
        except Exception as exc:
            logger.exception("Error executing task %s on robot %s", task_id, robot_id)
            failure = {"status": GoalStatus.STATUS_UNKNOWN, "timed_out": False, "reason": str(exc)}
        finally:
            if not cancel.is_set():
                if execution is not None and execution.stopped:
                    await self._release_stopped_execution(execution)
                elif execution is None and junction_node is not None:
                    await self._release_segment(robot_id, edge_keys, junction_node)

        if cancel.is_set():
            return
        if failure is None:
            if await self.db.release_busy_robot(robot_id):
                await self.redis.publish_robot_idle(robot_id)
            return

        failure.update(
            event_id=uuid4().hex,
            robot_id=robot_id,
            mission_id=mission_id,
            task_id=task_id,
            step_key=task.get("step_key"),
            attempts=(task.get("params") or {}).get("attempts", 0),
        )
        if not await self.db.record_task_failure(failure):
            if await self.db.release_busy_robot(robot_id):
                await self.redis.publish_robot_idle(robot_id)
            return
        logger.warning(
            "Task %s on %s failed: %s (status=%s)",
            task_id,
            robot_id,
            failure["reason"],
            failure["status"],
        )
        try:
            await self.redis.publish_nav2_failure(failure)
        except Exception:
            logger.exception("Failure event for %s will be recovered by the worker sweep", task_id)

    async def _run_primitive(
        self,
        robot_id: str,
        task: dict,
        lease: SegmentLease | None,
        source_node: str | None,
        execution: TaskExecution | None,
    ):
        primitive = task.get("primitive_type")
        target_node = task.get("target_node")
        result = None
        extra_params = {}
        if primitive == "NAVIGATE_TO" and target_node and self.rosbridge_client is not None:
            if execution is not None:
                result = await self._navigate_reserved(execution, target_node)
            else:
                result = await self.rosbridge_client.dispatch_navigate_to_node(
                    namespace=robot_id,
                    node_id=target_node,
                    segment_lease=lease,
                    source_node=source_node,
                )
            if not result.success or (
                execution is not None and execution.cancel_requested.is_set()
            ):
                return result
            if execution is not None:
                await self._release_stopped_execution(execution)
            await self.db.update_robot_telemetry(robot_id, current_node=target_node)
        elif primitive in ("WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD"):
            await asyncio.sleep(get_settings().LOAD_UNLOAD_DELAY_S)
            extra_params = {
                "cargo_verified": True,
                "action": primitive,
                "handled_by": robot_id,
                "node": target_node,
                "item": (task.get("params") or {}).get("item"),
            }
        elif primitive == "INSPECT_ZONE":
            reason = await self._inspection_failure(target_node, source_node)
            if reason is not None:
                return NavigationResult(
                    goal_id=f"inspect:{task['id']}",
                    action="inspect_zone",
                    status=GoalStatus.STATUS_ABORTED,
                    success=False,
                    values={
                        "inspection_result": "BLOCKED",
                        "node_id": target_node,
                        "reason": reason,
                    },
                )
            extra_params = {
                "inspection_result": "CLEAR",
                "inspected_by": robot_id,
                "checked_node": target_node,
            }

        if execution is not None and execution.cancel_requested.is_set():
            return result
        await self.db.complete_task_with_params(task["id"], robot_id, extra_params)
        await self.db.complete_mission_if_finished(task["mission_id"])
        return result

    async def _inspection_failure(self, target: str | None, source: str | None) -> str | None:
        if target is None or target != source:
            return "Robot has not reached the inspection node"
        graph = self.topo_graph.ensure_loaded() if self.topo_graph is not None else None
        redis = self.redis.redis
        if (
            await self.redis.is_node_quarantined(target)
            or (
                graph is not None
                and any(e["key"] in self.excluded_edges for e in graph.neighbors(target))
            )
            or (redis is not None and await redis.exists(f"sim:zone_blocked:{target}"))
        ):
            return "Zone is blocked or quarantined"
        return None

    async def _handoff_blocked_task(self, robot, task, source, cancel):
        async with self._assignments:
            if cancel.is_set():
                return
            excluded = [
                key for key, until in self._deferred_until.items() if until > time.monotonic()
            ]
            # Include this candidate even if the cooldown elapsed waiting for the DB.
            excluded.append(task["id"])
            candidate = None
            try:
                async with self.db.replace_blocked_task(robot, task, excluded) as (
                    replacement,
                    idle,
                ):
                    if replacement is not None:
                        candidate = TaskExecution(replacement["mission_id"], robot, None)
                        if replacement["primitive_type"] == "NAVIGATE_TO":
                            # Computing a path has no physical side effects. Overlap it
                            # with WAL flush; the executor cannot drive until commit.
                            candidate.initial_plan = asyncio.create_task(
                                self._compute_path(candidate, replacement["target_node"])
                            )
            except BaseException:
                if candidate is not None and candidate.initial_plan is not None:
                    candidate.initial_plan.cancel()
                    await asyncio.gather(candidate.initial_plan, return_exceptions=True)
                raise
            if candidate is not None:
                await self._start_execution(robot, replacement, None, source, execution=candidate)
        if idle:
            await self.redis.publish_robot_idle(robot)

    async def _compute_path(self, execution: TaskExecution, target: str) -> NavigationResult:
        bridge = self.rosbridge_client
        assert bridge is not None
        xy = bridge.node_xy(target)
        if xy is None:
            raise ValueError(f"Unknown navigation target {target}")
        pose = build_goal_pose(*xy, yaw=bridge._travel_heading(execution.robot_id, xy))
        return await bridge.path_action(
            execution.robot_id,
            "compute_path_to_pose",
            "ComputePathToPose",
            {"goal": pose, "use_start": False},
            execution.deadline - time.monotonic(),
            execution.cancel_requested,
        )

    async def _navigate_reserved(self, execution: TaskExecution, target: str):
        """Only FollowPath can move the robot. Every new plan passes the same gate."""
        bridge = self.rosbridge_client
        if bridge is None or self.topo_graph is None:
            raise RuntimeError("Physical routing requires ROSBridge and a map")
        cancel = execution.cancel_requested
        xy = bridge.node_xy(target)
        if xy is None:
            raise ValueError(f"Unknown navigation target {target}")
        deadline = execution.deadline
        graph = self.topo_graph.ensure_loaded()
        if self._path_reservations is None:
            self._path_reservations = await asyncio.to_thread(PathReservations, graph)
        capacity = int(graph.nodes[target].get("capacity", 1))
        delay = 1.0
        while True:
            if execution.initial_plan is None:
                plan = await self._compute_path(execution, target)
            else:
                plan = await execution.initial_plan
                execution.initial_plan = None
            if cancel.is_set() or plan.timed_out:
                return plan
            if plan.success:
                result = await self._follow_reserved(
                    execution, target, xy, capacity, plan.values["path"], deadline
                )
                if not result.values.get("invalid_path") or cancel.is_set():
                    return result
                await self._release_stopped_execution(execution)
            elif not plan.aborted:
                return plan
            # Dynamic obstacles may temporarily leave the planner no valid path.
            # Retry stationary within the original action budget.
            with contextlib.suppress(asyncio.TimeoutError, TimeoutError):
                await asyncio.wait_for(
                    cancel.wait(), min(delay, max(0, deadline - time.monotonic()))
                )
            if cancel.is_set():
                return NavigationResult(
                    plan.goal_id, plan.action, GoalStatus.STATUS_CANCELED, False
                )
            if time.monotonic() >= deadline:
                return NavigationResult(
                    plan.goal_id, plan.action, GoalStatus.STATUS_UNKNOWN, False, timed_out=True
                )
            delay = min(5.0, delay * 2)

    async def _follow_reserved(self, execution, target, xy, capacity, path, deadline):
        bridge = self.rosbridge_client
        assert bridge is not None and self._path_reservations is not None
        robot = execution.robot_id
        cancel = execution.cancel_requested
        keys, junctions = await asyncio.to_thread(self._path_reservations.segments, path, xy)
        if self.excluded_edges.intersection(keys) or not await self.redis.acquire_segment_lock(
            robot,
            keys,
            target,
            ttl=get_settings().SEGMENT_LOCK_TTL_S,
            junction_capacity=capacity,
            via_junctions=junctions,
        ):
            raise CorridorBusy
        execution.lease = SegmentLease(robot, keys, target, tuple(junctions))
        execution.stopped = False
        logger.info(
            "Reserved Nav2 path for %s to %s (plan stamp %s, %d edge/cell keys, %d junctions)",
            robot,
            target,
            path["header"].get("stamp"),
            len(keys),
            len(set(junctions) | {target}),
        )
        result = await bridge.path_action(
            robot,
            "follow_path",
            "FollowPath",
            {
                "path": path,
                "controller_id": "FollowPath",
                "goal_checker_id": "general_goal_checker",
            },
            deadline - time.monotonic(),
            cancel,
            execution.lease,
        )
        # path_action waits for a terminal controller result on cancel and timeout.
        execution.stopped = True
        return result

    async def _release_stopped_execution(self, execution: TaskExecution) -> None:
        lease = execution.lease
        if lease is None:
            return
        while not await self._release_segment(
            execution.robot_id, lease.edge_keys, lease.junction_node, lease.via_junctions
        ):
            await asyncio.sleep(0.5)
        execution.lease = None

    async def _release_segment(
        self,
        robot_id: str,
        edge_keys: list[str],
        junction_node: str | None,
        via_junctions: tuple[str, ...] = (),
    ) -> bool:
        if junction_node is None:
            return True
        try:
            await self.redis.release_segment_lock(robot_id, edge_keys, junction_node, via_junctions)
        except Exception:
            logger.exception("Could not release corridor for %s at %s", robot_id, junction_node)
            return False
        try:
            self._deferred_until.clear()
            await self.redis.publish_segment_released(junction_node)
        except Exception:
            logger.exception(
                "Could not announce corridor release for %s at %s", robot_id, junction_node
            )
        return True
