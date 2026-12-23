"""Part D without the database: the spot a box is handed over at, and who takes the steps after it."""

from test_c2b_followup import real_fleet

from stores.agents.handover import handover_steps
from stores.agents.handover_plan import handover_plan
from tasks.assignment import HANDED_PENALTY_M, Chooser

CARRY = {"required_capability": "CARRY", "params": {}, "depends_on": []}
TASKS = [
    {
        **CARRY,
        "id": "1",
        "step_key": "load",
        "primitive_type": "WAIT_FOR_LOAD",
        "target_node": "box_a_037",
        "affinity_group": "g",
        "status": "COMPLETED",
        "assigned_robot_id": "husky1",
        "params": {"item": "box_a_037"},
    },
    {
        **CARRY,
        "id": "2",
        "step_key": "drive",
        "primitive_type": "NAVIGATE_TO",
        "target_node": "dock",
        "affinity_group": "g",
        "status": "FAILED",
        "assigned_robot_id": "husky1",
        "depends_on": ["load"],
    },
    {
        **CARRY,
        "id": "3",
        "step_key": "unload",
        "primitive_type": "WAIT_FOR_UNLOAD",
        "target_node": "dock",
        "affinity_group": "g",
        "status": "PENDING",
        "params": {"item": "box_a_037"},
    },
]
LOADED = [
    {"robot": "husky1", "primitive_type": "WAIT_FOR_LOAD", "target_node": "box_a_037", "params": {}}
]
FLEET = [{**r, "status": "IDLE"} for r in real_fleet()]


def test_the_box_goes_back_on_its_own_spot_or_the_nearest_free_one():
    plan, _ = handover_plan(TASKS, {"robot_id": "husky1", "task_id": "2"}, FLEET, LOADED)
    assert plan["spot"] == "box_a_037" and "mir1" in plan["to"] and "husky1" not in plan["to"]
    taken = LOADED + [  # another box was put on A-037's spot meanwhile; A-042's spot is free
        {
            "robot": "mir1",
            "primitive_type": "WAIT_FOR_LOAD",
            "target_node": "box_a_042",
            "params": {},
        },
        {
            "robot": "mir1",
            "primitive_type": "WAIT_FOR_UNLOAD",
            "target_node": "box_a_037",
            "params": {},
        },
    ]
    plan, _ = handover_plan(TASKS, {"robot_id": "husky1", "task_id": "2"}, FLEET, taken, (0.6, 0.4))
    assert plan["spot"] != "box_a_037"


def test_the_new_carrier_keeps_the_old_keys_and_the_robot_that_handed_over_pays():
    plan, _ = handover_plan(TASKS, {"robot_id": "husky1", "task_id": "2"}, FLEET, LOADED)
    renames, steps = handover_steps(plan, "husky1")
    assert renames == {"drive": "drive~handed", "unload": "unload~handed"}
    assert [s["step_key"] for s in steps][-2:] == [
        "drive",
        "unload",
    ]  # later steps wait on "unload"
    assert {s["affinity_group"] for s in steps[2:]} == {"g~ho"} and steps[-1]["params"][
        "handed_from"
    ] == "husky1"
    task = {
        "target_node": "box_a_037",
        "required_capability": "CARRY",
        "params": {"handed_from": "husky1"},
    }
    chooser, graph = Chooser(), None
    husky = chooser.cost(graph, {"id": "husky1", "current_node": "box_a_037"}, task, set(), set())
    mir = chooser.cost(graph, {"id": "mir1", "current_node": "box_a_037"}, task, set(), set())
    assert husky - mir == HANDED_PENALTY_M
