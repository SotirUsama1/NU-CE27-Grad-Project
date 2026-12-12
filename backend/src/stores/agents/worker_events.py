"""The agent worker's event routing and its new-mission handler (split out of worker.py)."""

from __future__ import annotations

import json
import logging
from typing import Any

from stores.agents.state import WorkflowState
from stores.agents.worker_loops import WorkerLoops

logger = logging.getLogger(__name__)

#: Channel name -> handler name (matched on the suffix after ``cyberscape:``).
_MISSION = "mission:new"
_FAILURE = "failure:nav2"


class WorkerEvents(WorkerLoops):
    db: Any
    graph: Any

    async def _handle_failure(self, data: dict) -> dict | None:
        raise NotImplementedError

    async def handle_message(self, message) -> dict | None:
        """Decode one Pub/Sub message and run the matching workflow.

        Returns the final workflow state (or ``None`` when skipped).
        """
        channel = message.get("channel")
        if isinstance(channel, bytes):
            channel = channel.decode()
        payload = message.get("data")
        if isinstance(payload, bytes):
            payload = payload.decode()
        try:
            data = json.loads(payload) if isinstance(payload, str) else dict(payload)
        except (TypeError, ValueError):
            logger.warning("Worker dropping non-JSON payload on %s: %r", channel, payload)
            return None

        if isinstance(channel, str) and channel.endswith(_FAILURE):
            return await self._handle_failure(data)
        if isinstance(channel, str) and channel.endswith(_MISSION):
            return await self._handle_mission(data)
        logger.warning("Worker ignoring unknown channel %r", channel)
        return None

    async def _handle_mission(self, data: dict) -> dict | None:
        """Run the workflow for a submission or resume its persisted interpretation."""
        mission_id = data.get("mission_id")
        text = data.get("text")
        state: WorkflowState = {}

        if mission_id:
            # Echo guard: the worker shares this channel with the
            # dispatcher; only missions still awaiting a plan are ours.
            mission = await self.db.get_mission(mission_id) if self.db else None
            if mission is None:
                logger.warning("Worker skipping unknown mission %s", mission_id)
                return None
            if mission["status"] == "PARSED" and mission.get("plan"):
                plan = mission["plan"]
                if "steps" in plan:
                    state["dag_plan"] = plan
                    state["resuming_plan"] = True
                else:
                    state["intent"] = plan
            elif mission["status"] != "SUBMITTED":
                logger.debug(
                    "Worker skipping echo for mission %s (status %s)",
                    mission_id,
                    mission.get("status"),
                )
                return None
            text = text or mission.get("text")
        elif text:
            if self.db is not None:
                mission = await self.db.create_mission(text)
                mission_id = mission["id"]
        else:
            logger.warning("Worker dropping mission event with neither id nor text")
            return None

        state["text"] = text or ""
        if mission_id:
            state["mission_id"] = mission_id
        result = await self.graph.ainvoke(state)
        if not result.get("status"):
            return None
        logger.info("Mission %s processed -> %s", mission_id, result.get("status"))
        return result
