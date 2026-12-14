"""Expectations of the C5 planning cases (PLAN_* and EASY_*); never fed to the system under test."""

from benchmarks.expectations.model import CARRIERS, UR10E, Expectation

C5_EXPECTATIONS = {
    "PLAN_SIMPLE": Expectation(deliveries=(("box_a_037", "dock"),)),
    "PLAN_PARALLEL": Expectation(
        deliveries=(("box_c_107", "dock"), ("box_a_037", "dock")),
        forbidden=("box_c_004",),
        inspection=("dock", "box_a_037"),
        forced={"inspection": "jackal1"},
        eligible={"box_c_107": UR10E},
        three_way=True,
    ),
    "PLAN_PARALLEL_TRUCK_GATE": Expectation(
        deliveries=(("box_c_107", "dock"), ("box_a_037", "dock")),
        forbidden=("box_c_004",),
        inspection=("dock", "box_c_107"),
        forced={"inspection": "jackal1"},
        eligible={"box_c_107": UR10E},
        three_way=True,
    ),
    "PLAN_INFEASIBLE": Expectation(
        forbidden=("box_c_004",),
        reject_box="box_c_004",
        # level 1 is out of the UR10e's reach and 8 kg over the UR3e's 3 kg
        reject_terms=("level", "reach", "heavy", "8 kg", "required_shelf_levels", "min_payload_kg"),
    ),
    "EASY_SIMPLE": Expectation(
        deliveries=(("box_a_037", "dock"),), eligible={"box_a_037": CARRIERS}
    ),
    "EASY_PARALLEL": Expectation(
        deliveries=(("box_a_037", "dock"), ("box_d_006", "dock")),
        inspection=("dock", "box_a_037"),
        forced={"inspection": "jackal1"},
        eligible={"box_a_037": CARRIERS, "box_d_006": CARRIERS},
        three_way=True,
    ),
    "EASY_PARALLEL_TRUCK_GATE": Expectation(
        deliveries=(("box_a_037", "dock"), ("box_d_006", "dock")),
        inspection=("dock", "box_d_006"),
        forced={"inspection": "jackal1"},
        eligible={"box_a_037": CARRIERS, "box_d_006": CARRIERS},
        three_way=True,
    ),
    "EASY_SEQUENTIAL": Expectation(
        deliveries=(("box_a_037", "dock"),),
        start_after=("box_a_009", "box_a_037"),
        forced={"inspection": "jackal1"},
        eligible={"box_a_037": CARRIERS},
    ),
}
