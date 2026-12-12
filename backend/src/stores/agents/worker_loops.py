"""The agent worker's background loops: Pub/Sub listener (reconnecting) and periodic sweeps (split out of
worker.py)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any

from stores.redis.RedisStore import CHANNEL_MISSION_NEW, CHANNEL_NAV2_FAILURE

logger = logging.getLogger(__name__)

#: Pub/Sub channels the worker subscribes to.
CHANNELS = (CHANNEL_MISSION_NEW, CHANNEL_NAV2_FAILURE)


class WorkerLoops:
    redis: Any
    sweep_interval: float
    _stopping: asyncio.Event
    _pubsub_task: asyncio.Task | None

    async def handle_message(self, message) -> dict | None:
        raise NotImplementedError

    async def sweep_submitted_missions(self) -> list[dict]:
        raise NotImplementedError

    async def sweep_pending_failures(self) -> None:
        raise NotImplementedError

    async def run_forever(self, reconnect_interval: float = 1.0) -> None:
        """Run the Pub/Sub listener and background sweep loop concurrently."""
        pubsub_task = asyncio.create_task(self._pubsub_loop(reconnect_interval=reconnect_interval))
        sweep_task = asyncio.create_task(self._sweep_loop())
        try:
            await asyncio.gather(pubsub_task, sweep_task)
        except asyncio.CancelledError:
            pubsub_task.cancel()
            sweep_task.cancel()
            await asyncio.gather(pubsub_task, sweep_task, return_exceptions=True)

    async def _pubsub_loop(self, reconnect_interval: float = 1.0) -> None:
        """Subscribe to worker channels and reconnect after a lost connection."""
        while not self._stopping.is_set():
            redis = getattr(self.redis, "redis", None)
            if redis is not None:
                try:
                    async with contextlib.aclosing(redis.pubsub()) as pubsub:
                        await pubsub.subscribe(*CHANNELS)
                        logger.info("Agent worker listening on %s", ", ".join(CHANNELS))
                        async for message in pubsub.listen():
                            if self._stopping.is_set():
                                return
                            if message.get("type") == "message":
                                try:
                                    await self.handle_message(message)
                                except Exception:
                                    logger.exception(
                                        "Worker handler failed on %r", message.get("channel")
                                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Worker Pub/Sub disconnected (%s); reconnecting", exc)
            else:
                logger.warning("Worker Pub/Sub unavailable: Redis not connected")
            if not self._stopping.is_set():
                await asyncio.sleep(reconnect_interval)

    async def _sweep_loop(self) -> None:
        """Periodically recover unfinished missions and navigation failures."""
        while not self._stopping.is_set():
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=self.sweep_interval)
                break
            except (asyncio.TimeoutError, TimeoutError):  # noqa: UP041
                pass
            if self._stopping.is_set():
                break
            try:
                await self.sweep_submitted_missions()
            except Exception:  # pragma: no cover
                logger.exception("Worker mission sweep failed")
            try:
                await self.sweep_pending_failures()
            except Exception:  # pragma: no cover
                logger.exception("Worker failure sweep failed")
