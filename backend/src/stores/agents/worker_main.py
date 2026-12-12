"""Run the agent worker standalone: ``python -m stores.agents.worker`` (split out of worker.py)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal

from models import Database
from stores.agents.worker import MissionWorker
from stores.llm import build_llm
from stores.redis.RedisStore import RedisStore
from stores.topo.TopoGraphStore import TopoGraphStore
from utils.logging_utils import setup_logging

logger = logging.getLogger(__name__)


async def run() -> None:
    """Connect the stack and run the worker until cancelled."""
    setup_logging()
    db = Database()
    redis_client = RedisStore()
    await db.connect()
    await redis_client.connect()
    topo = TopoGraphStore()
    llm = build_llm()
    if llm is None:
        logger.info("No OPENAI_API_KEY configured: deterministic mode (rules only)")
    worker = MissionWorker(db=db, redis_client=redis_client, topo=topo, llm=llm)
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # not on Windows
            loop.add_signal_handler(sig, worker._stopping.set)
    try:
        await worker.run_forever()
    finally:
        with contextlib.suppress(Exception):
            await redis_client.disconnect()
        with contextlib.suppress(Exception):
            await db.disconnect()


def main() -> None:
    """Console entry point for the standalone agent worker."""
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        logger.info("Agent worker stopped")
