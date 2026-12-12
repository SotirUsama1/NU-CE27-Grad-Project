"""Simulation-time liveness monitor for the CyberScape orchestrator.

Phase 4: robots publish 1 Hz heartbeats stamped with the SIMULATION clock (Gazebo ``/clock``); timeouts are
judged against simulation time, never the wall clock, so a slow real-time factor cannot fake a dead robot.
Two tiers: after ``HEARTBEAT_TIMEOUT_S`` (3 s) the robot is held UNRESPONSIVE and heals on its next heartbeat;
after ``HEARTBEAT_QUARANTINE_S`` (10 s) it is QUARANTINED (tasks/quarantine.py: its last node and the node's edges
locked in Redis and excluded from routing, its in-flight task back in the pool). Only an administrative override
clears a quarantine.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from helpers.config import get_settings
from stores.redis.RedisStore import RedisStore
from tasks.periodic import Periodic
from tasks.quarantine import quarantine

if TYPE_CHECKING:  # the type only: C6 constitution §1
    from models import Database

logger = logging.getLogger(__name__)

MONITOR_SWEEP_INTERVAL_S = 1.0


class HeartbeatMonitor(Periodic):
    """Evaluates robot liveness using simulation time."""

    interval = MONITOR_SWEEP_INTERVAL_S

    def __init__(
        self,
        db: Database,
        redis_client: RedisStore,
        topo_graph=None,
        unresponsive_timeout: float | None = None,
        quarantine_timeout: float | None = None,
    ) -> None:
        self.db = db
        self.redis = redis_client
        self.topo_graph = topo_graph
        settings = get_settings()
        hold_s, quarantine_s = settings.HEARTBEAT_TIMEOUT_S, settings.HEARTBEAT_QUARANTINE_S
        self.unresponsive_timeout = hold_s if unresponsive_timeout is None else unresponsive_timeout
        self.quarantine_timeout = quarantine_s if quarantine_timeout is None else quarantine_timeout
        # Edge lock keys excluded from Dijkstra routing while quarantined (wired into the dispatcher in main)
        self.excluded_edges: set[str] = set()
        self._latest_sim_time: float | None = None
        super().__init__()

    async def record_heartbeat(
        self,
        robot_id: str,
        sim_time: float,
        x: float | None = None,
        y: float | None = None,
        yaw: float | None = None,
        current_node: str | None = None,
    ) -> None:
        """Persist a heartbeat and self-heal a Tier 1 hold; ``sim_time`` advances the monitor's view of the
        simulation clock (global to the whole fleet)."""
        sim_time = float(sim_time)
        if self._latest_sim_time is None or sim_time > self._latest_sim_time:
            self._latest_sim_time = sim_time
        await self.db.update_robot_telemetry(
            robot_id, x=x, y=y, yaw=yaw, sim_time=sim_time, current_node=current_node
        )
        robot = await self.db.get_robot(robot_id)
        if robot is not None and robot["status"] == "UNRESPONSIVE":
            status = await self._recover(robot_id)
            logger.info(
                "Robot %s recovered from UNRESPONSIVE (sim %.3f) -> %s", robot_id, sim_time, status
            )

    async def _recover(self, robot_id: str) -> str:
        """UNRESPONSIVE -> BUSY when it still has a claimed task, else IDLE."""
        status = "BUSY" if await self.db.count_claimed_tasks(robot_id) else "IDLE"
        await self.db.set_robot_status(robot_id, status)
        return status

    async def sweep(self, now_sim: float | None = None) -> list[str]:
        """Evaluate every monitored robot against simulation time; the transitions made, readable.
        ``now_sim`` defaults to the latest heartbeat time; with no heartbeat ever seen the sweep does nothing
        (a paused simulation can never time robots out)."""
        now = now_sim if now_sim is not None else self._latest_sim_time
        if now is None:
            return []
        actions: list[str] = []
        for robot in await self.db.get_monitored_robots():
            if robot.get("sim_time_last_seen") is None:  # not in the simulation yet: no timeout
                continue
            age, robot_id, status = (
                now - float(robot["sim_time_last_seen"]),
                robot["id"],
                robot["status"],
            )
            if age > self.quarantine_timeout:
                if status != "QUARANTINED":
                    await self._escalate_quarantine(robot_id, robot.get("current_node"))
                    actions.append(f"{robot_id}:QUARANTINED")
            elif age > self.unresponsive_timeout:
                if status in ("IDLE", "BUSY"):
                    await self.db.set_robot_status(robot_id, "UNRESPONSIVE")
                    actions.append(f"{robot_id}:UNRESPONSIVE")
            elif status == "UNRESPONSIVE":
                await self._recover(robot_id)
                actions.append(f"{robot_id}:RECOVERED")
        return actions

    async def _escalate_quarantine(self, robot_id: str, node: str | None) -> None:
        """Tier 2: quarantine the robot, its node, and incident edges."""
        self.excluded_edges.update(
            await quarantine(self.db, self.redis, self.topo_graph, robot_id, node)
        )
