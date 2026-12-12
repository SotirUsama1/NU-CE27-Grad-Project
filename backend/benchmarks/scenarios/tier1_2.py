"""The historical benchmark cases, tiers 1 and 2 (navigation, single and double transport)."""

from benchmarks.scenarios.model import Goal, Scenario, deliver, inspect, load, unload

TIER_1_2 = (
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
        "the shipping dock conveyor and the dock staging area before unloading.",  # C6 T015a
        (inspect("dock"), inspect("staging"), unload("box_b_001", "dock")),
        ((inspect("dock"), deliver("dock")), (inspect("staging"), deliver("dock"))),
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
)
