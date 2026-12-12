"""Standalone CyberScape agent worker process (Phase 6).

Consumes Redis Pub/Sub events and drives the LangGraph workflow: ``cyberscape:mission:new`` (``{mission_id}`` from
the API, or ``{text}`` to create one) is interpreted, grounded, sequenced, persisted and handed to the
dispatcher; ``cyberscape:failure:nav2`` (a Nav2 STATUS_ABORTED) is triaged (REPLAN / RETRY / ESCALATE). The
worker shares ``cyberscape:mission:new`` with the dispatcher: the execution node commits the plan before
publishing, and the worker only takes submissions or missions with an unfinished parsed plan. Loops in
worker_loops.py, routing in worker_events.py, run standalone with ``python -m stores.agents.worker``.
"""

from __future__ import annotations

import asyncio
import logging

from stores.agents.failure_event import failure_context_of
from stores.agents.graph import build_graph
from stores.agents.state import WorkflowState
from stores.agents.worker_sweeps import WorkerSweeps
from stores.topo.TopoGraphStore import TopoGraphStore

logger = logging.getLogger(__name__)


class MissionWorker(WorkerSweeps):
    """Event-driven agent worker: Pub/Sub in, LangGraph workflow out."""

    def __init__(
        self,
        db=None,
        redis_client=None,
        topo: TopoGraphStore | None = None,
        llm=None,
        graph=None,
        sweep_interval: float = 10.0,
    ):
        self.db = db
        self.redis = redis_client
        self.sweep_interval = sweep_interval
        self.graph = (
            graph
            if graph is not None
            else build_graph(db=db, topo=topo, llm=llm, redis_client=redis_client)
        )
        self._stopping = asyncio.Event()
        self._stop_event = self._stopping
        self._pubsub_task: asyncio.Task | None = None

    async def _handle_failure(self, data: dict) -> dict | None:
        """Run supervisory triage for one Nav2 failure event (payload: failure_event.failure_context_of)."""
        failure_context = failure_context_of(data)
        if failure_context is None:
            return None
        if failure_context.get("event_id") and self.db is not None:
            task = await self.db.get_task(failure_context["task_id"])
            active = ((task or {}).get("params") or {}).get("navigation_failure") or {}
            if active.get("event_id") != failure_context["event_id"]:
                return None
            failure_context.update(active)

        state: WorkflowState = {"failure_context": failure_context}
        if failure_context.get("mission_id"):
            state["mission_id"] = failure_context["mission_id"]
        result = await self.graph.ainvoke(state)
        if (
            self.redis is not None
            and failure_context.get("event_id")
            and result.get("decision") in {"RETRY", "REPLAN", "CANCELED"}
        ):
            await self.redis.publish_robot_idle(failure_context["robot_id"])
        logger.info(
            "Failure on robot %s triaged -> %s",
            failure_context.get("robot_id"),
            result.get("decision"),
        )
        return result


if __name__ == "__main__":  # python -m stores.agents.worker (docker-compose)
    from stores.agents.worker_main import main

    main()
