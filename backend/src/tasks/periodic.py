"""A background sweep that runs every ``interval`` seconds until stopped (split out of heartbeat.py)."""

from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)


class Periodic:
    interval = 1.0

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._stopping = asyncio.Event()

    async def sweep(self) -> object:
        raise NotImplementedError

    async def start(self) -> None:
        """Start the periodic sweep background task."""
        self._stopping.clear()
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        """Stop the background task."""
        self._stopping.set()
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    async def _run(self) -> None:
        while not self._stopping.is_set():
            try:
                await self.sweep()
            except Exception:  # pragma: no cover - keep the monitor alive
                logger.exception("Heartbeat sweep failed")
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=self.interval)
            except (asyncio.TimeoutError, TimeoutError):  # noqa: UP041 - distinct on py3.10
                continue
