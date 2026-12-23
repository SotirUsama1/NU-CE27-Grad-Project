"""No second handover from inside a handover, and never at the spot the robot could not reach (handover_plan.py).
H12 handover run 2, 2026-12-23: the drive back to box_a_037 failed and the offer named box_a_037 again."""

from test_handover import FLEET, LOADED, TASKS

from stores.agents.handover_plan import handover_plan


def test_a_failed_drive_to_a_handover_spot_gets_no_second_handover():
    tasks = [dict(t) for t in TASKS]
    tasks[1] |= {"step_key": "drive~ho", "target_node": "box_a_037"}
    plan, why = handover_plan(tasks, {"robot_id": "husky1", "task_id": "2"}, FLEET, LOADED)
    assert plan is None and "part of a handover" in why


def test_the_goal_it_could_not_reach_is_not_the_spot():
    tasks = [dict(t) for t in TASKS]
    tasks[1] |= {"target_node": "box_a_037"}
    moved = LOADED + [  # A-042's spot is free too
        {
            "robot": "mir1",
            "primitive_type": "WAIT_FOR_LOAD",
            "target_node": "box_a_042",
            "params": {},
        }
    ]
    plan, _ = handover_plan(tasks, {"robot_id": "husky1", "task_id": "2"}, FLEET, moved)
    assert plan["spot"] == "box_a_042"
