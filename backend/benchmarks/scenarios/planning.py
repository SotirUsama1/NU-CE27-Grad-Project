"""C5 planning experiment cases (docs/plans/warehouse-planning-experiment-brief.txt): opt-in, selected by ID
only. The texts are the planner's input verbatim; expectations live here and in planning.py, never in a prompt."""

from benchmarks.scenarios.model import Scenario, inspect, load, unload

PLANNING_SCENARIOS = (
    Scenario(
        "PLAN_SIMPLE",
        "Move box A-037 to the shipping dock conveyor.",
        (load("box_a_037"), unload("box_a_037", "dock")),
        opt_in=True,
    ),
    Scenario(
        "PLAN_PARALLEL",
        "Prepare two shipments. The delivery truck needs exactly one of boxes C-001 and C-107. Choose the one "
        "our available fleet can handle. Send box A-037 to the shipping dock conveyor. Before the robot "
        "carrying A-037 starts its trip from pickup to the conveyor, have a scout confirm the conveyor is "
        "clear. Finish both shipments as soon as possible.",
        (inspect("dock"), unload("box_a_037", "dock"), unload("box_c_107", "dock")),
        ((inspect("dock"), unload("box_a_037", "dock")),),
        parallel_robots=3,
        opt_in=True,
    ),
    Scenario(
        "PLAN_PARALLEL_TRUCK_GATE",
        "Prepare two shipments. The delivery truck needs exactly one of boxes C-107 and C-001. Choose the one "
        "our available fleet can handle. Send box A-037 to the shipping dock conveyor. Before the robot "
        "carrying the chosen box starts its trip from pickup to the truck, have a scout confirm the truck is "
        "clear. Finish both shipments as soon as possible.",
        (inspect("dock"), unload("box_c_107", "dock"), unload("box_a_037", "dock")),
        ((inspect("dock"), unload("box_c_107", "dock")),),
        parallel_robots=3,
        opt_in=True,
    ),
    Scenario(
        "PLAN_INFEASIBLE",
        "Move box C-001 to the delivery truck. Only this box is authorized.",
        expected="REJECTED",
        rejection_terms=("box_c_001", "c-001"),
        opt_in=True,
    ),
)
