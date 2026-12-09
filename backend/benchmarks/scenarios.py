"""Ground truth and fault triggers for the twelve warehouse benchmark scenarios, and the opt-in planning\nexperiment cases (C5; their plan/runtime/parallelism evaluation is in planning.py)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Goal:
    primitive: str
    node: str = ""
    item: str | None = None
    robot_type: str | None = None
    robot_id: str | None = None


@dataclass(frozen=True)
class Fault:
    kind: str
    node: str = ""
    robot_id: str | None = None
    reason: str = ""


@dataclass(frozen=True)
class Scenario:
    id: str
    text: str
    goals: tuple[Goal, ...] = ()
    dependencies: tuple[tuple[Goal, Goal], ...] = ()
    parallel_robots: int = 1
    expected: str = "COMPLETED"
    fault: Fault | None = None
    # For expected REJECTED: the rejection reason must name one of these (case-insensitive). A rejection for
    # another reason (unparsable text, timeout, unreadable or malformed JSON) is not a correct rejection.
    rejection_terms: tuple[str, ...] = ()
    # Opt-in cases run only when named with --scenarios; the default selection stays the historical twelve.
    opt_in: bool = False


def load(item: str) -> Goal:
    return Goal("WAIT_FOR_LOAD", item, item, "husky")


def unload(item: str, node: str, robot: str | None = None) -> Goal:
    return Goal("WAIT_FOR_UNLOAD", node, item, "husky", robot)


def inspect(node: str) -> Goal:
    return Goal("INSPECT_ZONE", node, robot_id="jackal1")


def deliver(node: str) -> Goal:
    return Goal("NAVIGATE_TO", node, robot_type="husky")


SCENARIOS = (
    Scenario("T1_01", "Go to centre of zone B.", (Goal("NAVIGATE_TO", "zone_b"),)),
    Scenario(
        "T1_02",
        "Move box A-001 from box A-001 to shipping dock conveyor.",
        (load("box_a_001"), unload("box_a_001", "dock")),
    ),
    Scenario(
        "T1_03",
        "Deliver box A-001 to loading bay 99.",
        expected="REJECTED",
        rejection_terms=("99",),  # the destination does not exist
    ),
    Scenario(
        "T2_01",
        "Prepare shipment box A-037. Before moving it to the shipping dock conveyor, "
        "have a scout inspect the shipping dock conveyor to confirm it is clear.",
        (inspect("dock"), load("box_a_037"), unload("box_a_037", "dock")),
        ((inspect("dock"), deliver("dock")), (load("box_a_037"), deliver("dock"))),
        parallel_robots=2,
    ),
    Scenario(
        "T2_02",
        "Transport box B-001 to the shipping dock conveyor, and in parallel inspect both "
        "the shipping dock conveyor and the delivery truck before unloading.",
        (inspect("dock"), inspect("truck"), unload("box_b_001", "dock")),
        ((inspect("dock"), deliver("dock")), (inspect("truck"), deliver("dock"))),
        parallel_robots=2,
    ),
    Scenario(
        "T2_03",
        "Simultaneously move box A-037 to centre of zone C and box D-004 to centre of "
        "zone B, making sure centre of zone C is inspected first.",
        (inspect("zone_c"), unload("box_a_037", "zone_c"), unload("box_d_004", "zone_b")),
        ((inspect("zone_c"), deliver("zone_c")),),
        parallel_robots=3,
    ),
    Scenario(
        "T3_01",
        "Deliver box A-037 to the shipping dock conveyor. Before delivering, inspect both "
        "the shipping dock conveyor and the delivery truck; if the shipping dock conveyor "
        "is blocked, divert to the delivery truck if clear.",
        (
            Goal("BLOCKED_INSPECTION", "dock", robot_id="jackal1"),
            inspect("truck"),
            unload("box_a_037", "truck"),
            Goal("PATCH_DAG"),
        ),
        ((inspect("truck"), deliver("truck")), (load("box_a_037"), deliver("truck"))),
        parallel_robots=2,
        fault=Fault("block_inspection", "dock"),
    ),
    Scenario(
        "T3_02",
        "Move box C-012 to the shipping dock conveyor; if the shipping dock conveyor "
        "becomes unreachable during transit, deliver it to the delivery truck instead.",
        (unload("box_c_012", "truck"), Goal("PATCH_DAG")),
        ((load("box_c_012"), deliver("truck")),),
        fault=Fault("nav2_abort", "dock", reason="Goal at dock unreachable: blocked corridor"),
    ),
    Scenario(
        "T3_03",
        "Inspect centre of zone D, then pick up box D-018 and deliver it to centre of zone A.",
        (
            inspect("zone_d"),
            unload("box_d_018", "zone_a", "husky2"),
            Goal("MAINTENANCE", robot_id="husky1"),
            Goal("PATCH_DAG"),
        ),
        ((inspect("zone_d"), deliver("box_d_018")),),
        fault=Fault("nav2_abort", "box_d_018", "husky1", "Robot motor fault / pinned"),
    ),
    Scenario(
        "T4_01",
        "Grab the cargo sitting in zone A at slot A-037 and send it over to the outgoing truck, "
        "making sure someone checks the drop-off spot beforehand.",
        (inspect("truck"), unload("box_a_037", "truck")),
        ((inspect("truck"), deliver("truck")),),
        parallel_robots=2,
    ),
    Scenario(
        "T4_02",
        "Pick up box B-042 and deliver it to an available shipping dock, avoiding any quarantined bays.",
        (unload("box_b_042", "truck"), Goal("AVOID", "dock")),
        fault=Fault("quarantine", "dock"),
    ),
    Scenario(
        "T4_03",
        "Inspect centre of zone C with a scout robot and then transport box C-031 to the delivery truck.",
        expected="REJECTED",
        fault=Fault("maintenance", robot_id="jackal1"),
        # the only scout (jackal1) is in maintenance, so nothing can inspect
        rejection_terms=("jackal1", "maintenance", "inspect", "scout"),
    ),
)


# C5 planning experiment (docs/plans/warehouse-planning-experiment-brief.txt): opt-in, selected by ID only.
# The texts are the planner's input verbatim; expectations live here and in planning.py, never in a prompt.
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
        (inspect("dock"), unload("box_a_037", "dock"), unload("box_c_107", "truck")),
        ((inspect("dock"), deliver("dock")), (load("box_a_037"), deliver("dock"))),
        parallel_robots=3,
        opt_in=True,
    ),
    Scenario(
        "PLAN_SWAP",
        "Prepare two shipments. The delivery truck needs exactly one of boxes C-107 and C-001. Choose the one "
        "our available fleet can handle. Send box A-037 to the shipping dock conveyor. Before the robot "
        "carrying the chosen box starts its trip from pickup to the truck, have a scout confirm the truck is "
        "clear. Finish both shipments as soon as possible.",
        (inspect("truck"), unload("box_c_107", "truck"), unload("box_a_037", "dock")),
        ((inspect("truck"), deliver("truck")), (load("box_c_107"), deliver("truck"))),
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

# C5 iteration 2, easy boxes (docs/plans/C5-planning-experiment, iteration 2): feasible, explicitly named boxes from
# Sim shelf_easy_boxes.yaml that also pass the backend catalog and fleet profiles. Opt-in, selected by ID only;
# expectations live in planning.py and never reach a prompt.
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
        (inspect("dock"), unload("box_a_037", "dock"), unload("box_d_006", "truck")),
        ((inspect("dock"), deliver("dock")), (load("box_a_037"), deliver("dock"))),
        parallel_robots=3,
        opt_in=True,
    ),
    Scenario(
        "EASY_SWAP",
        "Deliver A-037 to the shipping dock conveyor and D-006 to the delivery truck. Have a scout check the "
        "truck. The robot carrying D-006 may collect it immediately, but must wait for the truck check before "
        "starting its loaded trip there. Work on both shipments concurrently.",
        (inspect("truck"), unload("box_a_037", "dock"), unload("box_d_006", "truck")),
        ((inspect("truck"), deliver("truck")), (load("box_d_006"), deliver("truck"))),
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

ALL_SCENARIOS = SCENARIOS + PLANNING_SCENARIOS + EASY_SCENARIOS
