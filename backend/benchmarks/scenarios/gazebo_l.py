"""C6 T023: S1, S5 and S6 in Gazebo with husky2 and jackal1 only (husky1 is held in MAINTENANCE: its carry
failure, open since 2026-12-10, is not fixed). Same texts, goals and expectations as the dev cases they copy;
ids L_<case>. Opt-in; run with --mode gazebo and ROBOT_CARGO=1 (real PICK / PLACE by pick.py)."""

from dataclasses import replace

from benchmarks.scenarios.easy import EASY_SCENARIOS
from benchmarks.scenarios.ladder import LADDER_SCENARIOS
from benchmarks.scenarios.model import Fault, Goal, Scenario, inspect, load, unload

# S1–S9 of the ladder, one text each (S5 = EASY_SEQUENTIAL). S8's pick_fail is replaced by husky1's maintenance
COPIED = ("S1_1", "S2_1", "S3_1", "S4_1", "EASY_SEQUENTIAL", "S6_1", "S7_1", "S8_1", "S9_1")
HUSKY1_OUT = Fault("maintenance", robot_id="husky1")
BY_ID = {scenario.id: scenario for scenario in EASY_SCENARIOS + LADDER_SCENARIOS}
GAZEBO_SCENARIOS = tuple(
    replace(BY_ID[case], id=f"L_{case}", fault=HUSKY1_OUT, opt_in=True) for case in COPIED
)
# The whole fleet working (husky1 after its carry fix, husky2, jackal1 and Peter's MiR-250 mir1), ids LH_<case>:
# S1–S9 plus the truck gate. No fault: S8's pick_fail is not simulated in Gazebo
WITH_HUSKY1 = (*COPIED, "EASY_PARALLEL_TRUCK_GATE")
GAZEBO_SCENARIOS += tuple(
    replace(BY_ID[case], id=f"LH_{case}", fault=None, opt_in=True) for case in WITH_HUSKY1
)
# Gazebo runs pick only boxes that move (FIXED_BOXES_UNPICKABLE): C-107 is static in the world, so S4 offers C-104
# instead, the same kind of box (8 kg, a UR10e only) that moves. S3 keeps its text (expectations: D-006 only)
C104 = "box_c_104"
GAZEBO_SCENARIOS = tuple(
    replace(
        case, text=case.text.replace("C-107", "C-104"), goals=(load(C104), unload(C104, "dock"))
    )
    if case.id.endswith("_S4_1")
    else case
    for case in GAZEBO_SCENARIOS
)
# S10 with an order (the truck gate lets both carriers start at once): the check first, then both carriers. Its goals
# take any robot that delivers the box (the husky-only ones of unload() cannot count mir1's deliveries)
BOXES = ("box_a_037", "box_d_006")
GAZEBO_SCENARIOS += (
    Scenario(
        "LH_CHECK_THEN_BOTH",
        "First have the scout inspect the shipping dock conveyor. Only after that inspection is complete, send two "
        "transport robots at the same time: one collects A-037 and the other collects D-006. Both boxes are "
        "delivered to the shipping dock conveyor.",
        (inspect("dock"), *(Goal("WAIT_FOR_UNLOAD", "dock", box) for box in BOXES)),
        tuple((inspect("dock"), Goal("NAVIGATE_TO", box)) for box in BOXES),
        parallel_robots=2,
        opt_in=True,
    ),
)
# Recovery with real blocks (tests/run_gazebo_l.sh BLOCK_AT, BLOCK_AT2). LH_TWO_STUCK: two boxes, two places whose ways
# do not meet, so both robots drive loaded at the same time. LH_ASK_PERSON: mir1 is out, so nobody can take the box
# over (no HANDOVER) and Part E asks a person; needs PERSON_QUESTION_S > 0 (benchmarks/__init__.py sets 0)
# and PERSON_ANSWERS. Its SR is 0 by design: the box ends at the place the person approved, not at the dock
GAZEBO_SCENARIOS += (
    Scenario(
        "LH_TWO_STUCK",
        "Deliver A-037 to the shipping dock conveyor and A-060 to the middle of zone B. Work on both shipments at the "
        "same time, with two robots.",
        (
            Goal("WAIT_FOR_UNLOAD", "dock", "box_a_037"),
            Goal("WAIT_FOR_UNLOAD", "zone_b", "box_a_060"),
        ),
        parallel_robots=2,
        opt_in=True,
    ),
    Scenario(
        "LH_ASK_PERSON",
        "Deliver A-037 to the shipping dock conveyor.",
        (Goal("WAIT_FOR_UNLOAD", "dock", "box_a_037"),),
        fault=Fault("maintenance", robot_id="mir1"),
        opt_in=True,
    ),
)
