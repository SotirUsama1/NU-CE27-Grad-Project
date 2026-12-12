"""C5 iteration 2, easy boxes (docs/plans/C5-planning-experiment, iteration 2): feasible, explicitly named boxes
from Sim shelf_easy_boxes.yaml that also pass the backend catalog and fleet profiles. Opt-in, selected by ID only;
expectations live in planning.py and never reach a prompt."""

from benchmarks.scenarios.model import Goal, Scenario, inspect, load, unload

EASY_SCENARIOS = (
    Scenario(
        "EASY_SIMPLE",
        "Move box A-037 from box A-037 to the shipping dock conveyor.",
        (load("box_a_037"), unload("box_a_037", "dock")),
        opt_in=True,
    ),
    Scenario(
        "EASY_PARALLEL",
        "Deliver A-037 to the shipping dock conveyor and D-006 to the delivery truck. Have a scout check the "
        "conveyor. The robot carrying A-037 may collect it immediately, but must wait for the conveyor check "
        "before starting its loaded trip there. Work on both shipments concurrently.",
        (inspect("dock"), unload("box_a_037", "dock"), unload("box_d_006", "dock")),
        ((inspect("dock"), unload("box_a_037", "dock")),),
        parallel_robots=3,
        opt_in=True,
    ),
    Scenario(
        "EASY_PARALLEL_TRUCK_GATE",
        "Deliver A-037 to the shipping dock conveyor and D-006 to the delivery truck. Have a scout check the "
        "truck. The robot carrying D-006 may collect it immediately, but must wait for the truck check before "
        "starting its loaded trip there. Work on both shipments concurrently.",
        (inspect("dock"), unload("box_a_037", "dock"), unload("box_d_006", "dock")),
        ((inspect("dock"), unload("box_d_006", "dock")),),
        parallel_robots=3,
        opt_in=True,
    ),
    Scenario(
        "EASY_SEQUENTIAL",
        "First have the scout inspect the shelf location of box A-009. Only after that inspection is complete, "
        "send a transport robot to collect A-037 and deliver it to the shipping dock conveyor.",
        (inspect("box_a_009"), load("box_a_037"), unload("box_a_037", "dock")),
        ((inspect("box_a_009"), Goal("NAVIGATE_TO", "box_a_037", robot_type="husky")),),
        parallel_robots=2,
        opt_in=True,
    ),
)
