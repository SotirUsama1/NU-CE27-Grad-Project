"""C7 US1 AC3 on L_S6_1's own plan: M0+'s swap of A-037 and D-006, expanded and ordered by the validator.

With one carrier the robot picks A-037 and then stops: its put-down waits for D-006 to be picked, and it may not
start D-006 while it holds A-037. Before C7 it went on to pick D-006 with A-037 still in the gripper (Gazebo,
C6 T023). The plan itself is rejected by US2 before it runs; this test fixes the dispatcher's part alone.
With two carriers the swap runs to the end (US1 AC4).
"""

import pytest
from cargo_trips import run
from test_planning_easy import BACKEND, fleet
from test_stress_failures import services as postgres_redis_services

from benchmarks.rules.message import Brief
from benchmarks.rules.plan import plan
from stores.agents.compact import CompactPlan
from stores.agents.compact.expand import expand_plan
from stores.agents.interpretation.schema import PlannedMissionDAG
from stores.agents.validator import validate_dag
from stores.topo import TopoGraphStore

services = postgres_redis_services
SWAP = "Swap the places of A-037 and D-006."
CARRIERS = {"robots_that_can_carry": ["husky1", "husky2"]}


def swap_steps() -> list[dict]:
    facts = {box: {"id": box, **CARRIERS} for box in ("box_a_037", "box_d_006")}
    compact = CompactPlan.model_validate(plan(Brief(SWAP, facts)))
    dag = PlannedMissionDAG.model_validate(expand_plan(compact))
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    grounded, errors = validate_dag(dag, topo, fleet(), [], text=SWAP)
    assert grounded is not None, errors
    return grounded["steps"]


async def start(db, robots: list[str]) -> str:
    profiles = {robot["id"]: robot for robot in fleet()}
    for robot in robots:
        profile = profiles[robot]
        await db.register_robot(
            robot, "dock", profile["robot_type"], profile["capabilities"], profile["specs"]
        )
    mission_id = (await db.create_mission(SWAP, status="PLANNED"))["id"]
    await db.create_tasks_batch(mission_id, swap_steps())
    return mission_id


@pytest.mark.asyncio
async def test_one_carrier_does_not_pick_the_second_box_while_holding_the_first(services):
    db, _ = services
    mission_id = await start(db, ["husky2"])
    done = [await run(db, "husky2") for _ in range(3)]
    assert done[2] is None, done
    rows = {row["step_key"]: row for row in await db.list_mission_tasks(mission_id)}
    assert [(rows[key]["primitive_type"], rows[key]["target_node"]) for key in done[:2]] == [
        ("NAVIGATE_TO", "box_a_037"),
        ("WAIT_FOR_LOAD", "box_a_037"),
    ]


@pytest.mark.asyncio
async def test_two_carriers_finish_the_swap(services):
    db, _ = services
    mission_id = await start(db, ["husky1", "husky2"])
    for _ in range(10):
        first, second = await run(db, "husky1"), await run(db, "husky2")
        if first is None and second is None:
            break
    rows = await db.list_mission_tasks(mission_id)
    assert {row["status"] for row in rows} == {"COMPLETED"}
    holders = {row["affinity_group"]: row["assigned_robot_id"] for row in rows}
    assert sorted(holders.values()) == ["husky1", "husky2"]
