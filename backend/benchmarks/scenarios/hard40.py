"""The hard missions as opt-in scenarios. Their verdict is benchmarks/evaluate/final_boxes.py, not SR: a goal
list cannot say "any three of these four". Run them with FIXED_BOXES_UNPICKABLE=1 (tests/run_hard40.sh)."""

from dataclasses import replace

from benchmarks.expectations.hard40 import ANSWERS
from benchmarks.scenarios.hard40_texts import TEXTS
from benchmarks.scenarios.ladder_f5 import PICK_FAILS
from benchmarks.scenarios.model import Fault, Goal, Scenario

CLOSED = Fault("nav2_abort", "staging", reason="Goal at staging unreachable: blocked corridor")
FAULTS = {
    "H17": Fault("quarantine", "staging"),
    "H26": CLOSED,
    "H27": PICK_FAILS,
    "H28": Fault("robot_stops", "box_a_037", reason="Robot motor fault: it does not move"),
    "H29": Fault("closed_to_others", "box_a_037", reason="Goal unreachable: blocked corridor"),
    "H30": CLOSED,
    "H31": Fault("pick_then_drive", "dock", reason="NOT_REACHABLE: the arm does not reach the box"),
}


def scenario(case: str) -> Scenario:
    answer = ANSWERS[case]
    return Scenario(
        case,
        TEXTS[case],
        tuple(Goal("WAIT_FOR_UNLOAD", node, box) for box, node in answer.final),
        expected="REJECTED" if answer.reject else answer.ends[0],
        fault=FAULTS.get(case),
        rejection_terms=answer.reject,
        opt_in=True,
    )


HARD40_SCENARIOS = tuple(scenario(case) for case in TEXTS)
# In Gazebo the benchmark fails no drive of these: a real obstacle closes the place once the boxes are on their robots
# (tests/lib/close_place.sh), and Nav2 has to find that out by itself
REALLY_CLOSED = ("H26", "H29", "H30")
HARD40_SCENARIOS += tuple(
    replace(scenario(case), id=f"LH_{case}", fault=None) for case in REALLY_CLOSED
)
