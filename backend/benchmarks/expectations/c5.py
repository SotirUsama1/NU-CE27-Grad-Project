"""Expectations of the C5 planning cases (PLAN_* and EASY_*); never fed to the system under test."""

from benchmarks.expectations.model import HUSKIES, Expectation

C5_EXPECTATIONS = {
    "PLAN_SIMPLE": Expectation(deliveries=(("box_a_037", "dock"),)),
    "PLAN_PARALLEL": Expectation(
        deliveries=(("box_c_107", "dock"), ("box_a_037", "dock")),
        forbidden=("box_c_001",),
        inspection=("dock", "box_a_037"),
        forced={"box_c_107": "husky1", "inspection": "jackal1"},
        three_way=True,
    ),
    "PLAN_PARALLEL_TRUCK_GATE": Expectation(
        deliveries=(("box_c_107", "dock"), ("box_a_037", "dock")),
        forbidden=("box_c_001",),
        inspection=("dock", "box_c_107"),
        forced={"box_c_107": "husky1", "inspection": "jackal1"},
        three_way=True,
    ),
    "PLAN_INFEASIBLE": Expectation(
        forbidden=("box_c_001",),
        reject_box="box_c_001",
        reject_terms=("depth", "deep", "0.78", "shelf_box_depth_m"),
    ),
    "EASY_SIMPLE": Expectation(
        deliveries=(("box_a_037", "dock"),), eligible={"box_a_037": HUSKIES}
    ),
    "EASY_PARALLEL": Expectation(
        deliveries=(("box_a_037", "dock"), ("box_d_006", "dock")),
        inspection=("dock", "box_a_037"),
        forced={"inspection": "jackal1"},
        eligible={"box_a_037": HUSKIES, "box_d_006": HUSKIES},
        three_way=True,
    ),
    "EASY_PARALLEL_TRUCK_GATE": Expectation(
        deliveries=(("box_a_037", "dock"), ("box_d_006", "dock")),
        inspection=("dock", "box_d_006"),
        forced={"inspection": "jackal1"},
        eligible={"box_a_037": HUSKIES, "box_d_006": HUSKIES},
        three_way=True,
    ),
    "EASY_SEQUENTIAL": Expectation(
        deliveries=(("box_a_037", "dock"),),
        start_after=("box_a_009", "box_a_037"),
        forced={"inspection": "jackal1"},
        eligible={"box_a_037": HUSKIES},
    ),
}
