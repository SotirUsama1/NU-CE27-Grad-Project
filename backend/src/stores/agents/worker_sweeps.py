"""The agent worker's recovery sweeps (missed submissions, stale parsed missions, pending navigation failures)
and its start / stop (split out of worker.py)."""

from __future__ import annotations

import asyncio
import contextlib
import logging

from helpers.config import get_settings
from stores.agents.worker_events import WorkerEvents

logger = logging.getLogger(__name__)


class WorkerSweeps(WorkerEvents):
    async def sweep_pending_failures(self) -> None:
        if self.db is None or not hasattr(self.db, "list_pending_failures"):
            return
        for failure in await self.db.list_pending_failures():
            if self._stopping.is_set():
                return
            try:
                await self._handle_failure(failure)
            except Exception:
                logger.exception("Could not recover failure for task %s", failure.get("task_id"))

    async def sweep_submitted_missions(self) -> list[dict]:
        """Process missed submissions and resume stale PARSED missions."""
        if self.db is None:
            return []
        results = []
        grace_seconds = get_settings().MISSION_RECOVERY_GRACE_S
        for mission in await self.db.list_recoverable_missions(grace_seconds):
            if self._stopping.is_set():
                break
            try:
                result = await self._handle_mission({"mission_id": mission["id"]})
                if result is not None:
                    results.append(result)
            except Exception:
                logger.exception("Failed to process orphaned mission %s", mission["id"])
        return results

    def start(self, reconnect_interval: float = 1.0) -> asyncio.Task:
        """Run the worker (Pub/Sub loop + sweep loop) as a background task."""
        self._stopping.clear()
        self._pubsub_task = asyncio.create_task(
            self.run_forever(reconnect_interval=reconnect_interval)
        )
        return self._pubsub_task

    async def stop(self) -> None:
        """Signal all worker loops to stop and wait for them."""
        self._stopping.set()
        if self._pubsub_task is not None:
            self._pubsub_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._pubsub_task
            self._pubsub_task = None
