"""Virtual sim-time clock for mock missions (step 5).

All mock robots, the dispatcher and the heartbeat watchdog sleep on this clock instead of real time.
The driver (run) lets every coroutine finish what it can do now, then jumps straight to the next
wake-up time. So a 5-minute mission runs in well under a second, the time stamps are exact sim
seconds, and the same plan always gives the same timeline (tests do not depend on machine speed).

pace > 0 slows it down for watching: pace real seconds per sim second (0.05 = 20x faster than real).
In step 9 (ROS 2) this is replaced by Gazebo's /clock.
"""
from __future__ import annotations

import asyncio
import heapq
import itertools

SETTLE_YIELDS = 50   # loop turns given to message chains before time moves on (they need only a few)


class Deadlock(RuntimeError):
    """Nothing is scheduled any more, but the mission is not finished."""


class VirtualClock:
    def __init__(self, pace: float = 0.0):
        self._now = 0.0
        self._timers: list[tuple[float, int, asyncio.Future]] = []
        self._seq = itertools.count()
        self.pace = pace

    def now(self) -> float:
        return self._now

    async def sleep(self, seconds: float) -> None:
        fut = asyncio.get_running_loop().create_future()
        heapq.heappush(self._timers, (self._now + max(0.0, seconds), next(self._seq), fut))
        await fut

    async def run(self, done: asyncio.Event) -> None:
        """Drive time forward until `done` is set."""
        while True:
            for _ in range(SETTLE_YIELDS):
                await asyncio.sleep(0)
            if done.is_set():
                return
            while self._timers and self._timers[0][2].done():      # cancelled sleepers
                heapq.heappop(self._timers)
            if not self._timers:
                raise Deadlock('nothing is scheduled but the mission is not finished')
            t = self._timers[0][0]
            if self.pace:
                await asyncio.sleep((t - self._now) * self.pace)
            self._now = t
            while self._timers and self._timers[0][0] <= t:          # wake everyone due now
                _, _, fut = heapq.heappop(self._timers)
                if not fut.done():
                    fut.set_result(None)
