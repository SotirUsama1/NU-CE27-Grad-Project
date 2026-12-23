"""The robot that handed a box over does not take it back while another carrier can (tasks/handed_back.py).
H12 handover run, 2026-12-23: after PASS_OVER_S husky1 took the pick-up of the box it had handed to mir1."""

import pytest
from test_dispatch_scope import DB, GRAPH, TASK

from tasks import assignment
from tasks.assignment import Chooser

HANDED = TASK | {"id": "t9", "params": {"handed_from": "husky1"}}


async def better(robots, statuses=None, idle=None):
    db = DB(robots)
    for r in db.robots:
        r["status"] = (statuses or {}).get(r["id"], "IDLE")
    if idle is not None:
        db.list_idle_robots = lambda: _rows([r for r in db.robots if r["id"] in idle])
    me = next(r for r in db.robots if r["id"] == "husky1")
    return await Chooser().better_robot(db, GRAPH, me, HANDED, set())


async def _rows(rows):
    return rows


@pytest.mark.asyncio
async def test_the_handing_robot_passes_the_box_over_with_no_time_limit(monkeypatch):
    monkeypatch.setattr(
        assignment, "PASS_OVER_S", -1.0
    )  # passed over too long: still not taken back
    assert await better({"husky1": "box_a_037", "mir1": "home"}) == "mir1"


@pytest.mark.asyncio
async def test_a_busy_carrier_still_counts_but_one_in_maintenance_does_not():
    at = {"husky1": "box_a_037", "mir1": "home"}
    assert await better(at, {"mir1": "BUSY"}, idle={"husky1"}) == "mir1"
    assert await better(at, {"mir1": "MAINTENANCE"}, idle={"husky1"}) is None
