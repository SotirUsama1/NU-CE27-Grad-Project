"""C6 T023: the Gazebo copies of S1, S5 and S6 keep their dev case's text, goals and expectation, with husky1
held in MAINTENANCE. C7 US2: L_S6_1 is a swap with one carrier left, so its expectation is the rejection."""

from benchmarks.expectations import EXPECTATIONS, Expectation
from benchmarks.scenarios import ALL_SCENARIOS

BY_ID = {scenario.id: scenario for scenario in ALL_SCENARIOS}


def test_each_gazebo_case_copies_its_dev_case_with_husky1_out():
    for case in ("S1_1", "EASY_SEQUENTIAL", "S6_1"):
        copy, dev = BY_ID[f"L_{case}"], BY_ID[case]
        assert (copy.text, copy.goals, copy.dependencies) == (dev.text, dev.goals, dev.dependencies)
        assert copy.fault is not None and copy.fault.kind == "maintenance"
        assert copy.fault.robot_id == "husky1" and copy.opt_in
        if case != "S6_1":
            assert EXPECTATIONS[f"L_{case}"] == EXPECTATIONS[case]
    assert EXPECTATIONS["L_S6_1"] == Expectation(
        reject_box="box_a_037", reject_terms=("swap", "free spot")
    )
