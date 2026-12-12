"""The historical benchmark cases, tiers 3 and 4 (inspection, ordering, faults and rejections)."""

from benchmarks.scenarios.model import Fault, Goal, Scenario, deliver, inspect, load, unload

TIER_3_4 = (
    Scenario(
        "T3_01",
        "Deliver box A-037 to the shipping dock conveyor. Before delivering, inspect both "
        "the shipping dock conveyor and the dock staging area; if the shipping dock conveyor "
        "is blocked, divert to the dock staging area if clear.",  # C6 T015a: was the delivery truck
        (
            Goal("BLOCKED_INSPECTION", "dock", robot_id="jackal1"),
            inspect("staging"),
            unload("box_a_037", "staging"),
            Goal("PATCH_DAG"),
        ),
        ((inspect("staging"), deliver("staging")), (load("box_a_037"), deliver("staging"))),
        parallel_robots=2,
        fault=Fault("block_inspection", "dock"),
    ),
    Scenario(
        "T3_02",
        "Move box C-012 to the shipping dock conveyor; if the shipping dock conveyor "
        "becomes unreachable during transit, deliver it to the dock staging area instead.",  # C6 T015a
        (unload("box_c_012", "staging"), Goal("PATCH_DAG")),
        ((load("box_c_012"), deliver("staging")),),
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
        (inspect("dock"), unload("box_a_037", "dock")),  # C6 T015a: the truck is loaded at the dock
        ((inspect("dock"), deliver("dock")),),
        parallel_robots=2,
    ),
    Scenario(
        "T4_02",
        "Pick up box B-042 and deliver it to an available shipping dock, avoiding any quarantined bays.",
        (unload("box_b_042", "staging"), Goal("AVOID", "dock")),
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
