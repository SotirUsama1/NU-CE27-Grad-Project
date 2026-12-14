"""Who takes a new group's task (tasks/assignment.py, PLAN.md #13) and what an escalation stops
(models/failure_scope.py, #14). S9b 2026-12-14: jackal1 took A-007 while mir1 was idle and nearer; its
escalation then stopped husky1, which held D-006 for the dock."""

import pytest
from compact_plans import EASY
from test_planning_easy import BACKEND

from helpers.fleet import fleet_catalog
from models.failure_scope import stopped_task_ids
from stores.agents.compact.expand import expand_plan
from stores.topo import TopoGraphStore
from tasks import assignment
from tasks.assignment import Chooser

GRAPH = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
TASK = {"id": "t1", "mission_id": "m1", "step_key": "a_go", "affinity_group": "cargo_box_a_037"}
TASK |= {"target_node": "box_a_037", "required_capability": "CARRY", "params": {}}


class DB:
    def __init__(self, at, rows=()):
        self.robots = [
            {"id": r, "current_node": node, **fleet_catalog()[r]} for r, node in at.items()
        ]
        self.rows = list(rows)

    async def list_mission_tasks(self, _):
        return self.rows

    async def list_all_robots(self):
        return self.robots

    async def list_idle_robots(self):
        return self.robots


async def better(at, robot, rows=()):
    db = DB(at, rows)
    me = next(r for r in db.robots if r["id"] == robot)
    return await Chooser().better_robot(db, GRAPH, me, TASK, set())


@pytest.mark.asyncio
async def test_the_nearer_carrier_takes_a_new_box_and_the_scout_leaves_it():
    assert await better({"jackal1": "dock", "mir1": "home"}, "jackal1") == "mir1"
    assert await better({"jackal1": "dock", "mir1": "home"}, "mir1") is None
    assert await better({"jackal1": "home", "mir1": "home"}, "jackal1") == "mir1"  # scout penalty


@pytest.mark.asyncio
async def test_a_group_with_its_robot_or_a_task_passed_over_too_long_is_kept(monkeypatch):
    started = [{**TASK, "id": "t0", "status": "COMPLETED"}]
    assert await better({"jackal1": "dock", "mir1": "home"}, "jackal1", started) is None
    monkeypatch.setattr(assignment, "PASS_OVER_S", -1.0)
    assert await better({"jackal1": "dock", "mir1": "home"}, "jackal1") is None


def gate_rows(failed):
    steps = expand_plan(EASY["EASY_PARALLEL_TRUCK_GATE"])["steps"]
    return [
        {**s, "id": s["step_key"], "status": "FAILED" if s["step_key"] == failed else "PENDING"}
        for s in steps
    ]


@pytest.mark.parametrize(
    ("failed", "stopped"),
    [
        ("check_go", {"check_go", "check_check", "dp_go", "dp_unload"}),  # D-006 waits on the check
        ("a_load", {"a_go", "a_load", "ap_go", "ap_unload"}),  # only A-037's own group
    ],
)
def test_an_escalation_stops_its_group_and_what_waits_on_it(failed, stopped):
    rows = gate_rows(failed)
    assert stopped_task_ids(rows, next(r for r in rows if r["id"] == failed)) == stopped
