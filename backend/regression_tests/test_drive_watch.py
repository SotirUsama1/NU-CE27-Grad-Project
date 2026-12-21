"""The no-progress clock of a task drive (tasks/drive_watch.py); its distance: test_drive_distance.py."""

import asyncio
from types import SimpleNamespace

from helpers.config import get_settings
from tasks import drive_watch

# a corridor round a wall: start (0, 0) -> (0, 10) -> (10, 10) -> goal (10, 0); straight it is 10 m, along it 30
TOPO = SimpleNamespace(
    nodes={
        n: {"x": x, "y": y}
        for n, (x, y) in {"a": (0, 0), "b": (0, 10), "c": (10, 10), "g": (10, 0)}.items()
    },
    edges=[{"from": "a", "to": "b"}, {"from": "b", "to": "c"}, {"from": "c", "to": "g"}],
)


class Stop:
    def __init__(self):
        self.stalled = False

    def stall(self):
        self.stalled = True


def run(poses, traffic=None, lease=True, seconds=0.3, wait_limit=0.15, ticks=60):
    """Drives ``poses`` (one per tick, the last one stays) and returns (stalled, report)."""
    bridge = SimpleNamespace(poses={}, traffic=traffic or {})
    dispatcher = SimpleNamespace(
        rosbridge_client=bridge, topo_graph=SimpleNamespace(ensure_loaded=lambda: TOPO)
    )
    execution = SimpleNamespace(robot_id="husky1", lease=object() if lease else None)
    stop, report = Stop(), {}

    async def main():
        settings = get_settings()
        old = settings.NAV_NO_PROGRESS_S, settings.NAV_WAIT_LIMIT_S, drive_watch.LOOK_S
        settings.NAV_NO_PROGRESS_S, settings.NAV_WAIT_LIMIT_S, drive_watch.LOOK_S = (
            seconds,
            wait_limit,
            0.01,
        )
        try:
            watch = asyncio.create_task(
                drive_watch.watch_progress(dispatcher, execution, "g", stop, report)
            )
            for i in range(ticks):
                bridge.poses["husky1"] = (*poses[min(i, len(poses) - 1)], 0.0)
                await asyncio.sleep(0.01)
                if watch.done():
                    break
            watch.cancel()
        finally:
            settings.NAV_NO_PROGRESS_S, settings.NAV_WAIT_LIMIT_S, drive_watch.LOOK_S = old

    asyncio.run(main())
    return stop.stalled, report


def test_a_robot_that_gets_no_closer_is_stopped_with_a_reason():
    back_and_forth = [(0, 0), (0, 0.5)] * 30
    stalled, report = run(back_and_forth)
    assert stalled and report["left_m"] >= 29 and report["driven_m"] > 1
    assert (
        report["reason"].startswith("husky1 got no closer for")
        and "on its way to g" in report["reason"]
    )


def test_a_robot_on_its_way_is_left_alone():
    along = (
        [(0, y / 2) for y in range(21)]
        + [(x / 2, 10) for x in range(21)]
        + [(10, 10 - y / 2) for y in range(21)]
    )
    assert run(along, ticks=63)[0] is False


def test_waiting_pauses_the_clock_until_the_wait_limit():
    stalled, report = run(
        [(0, 0)], traffic={"husky1": "YIELD letting mir1 pass (1.1 m)"}, seconds=10
    )
    assert stalled and report["reason"].startswith("husky1 waited")


def test_no_route_yet_means_no_clock():
    assert run([(0, 0)], lease=False)[0] is False
