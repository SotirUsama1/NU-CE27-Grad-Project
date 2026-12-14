"""Expectations of the C6 ladder dev texts (benchmarks/scenarios/ladder.py); never fed to the system under test.

Rack D1-0 level 2 holds D-001 (0.85 m wide), which no arm takes, D-003 and D-005 (8 kg, 0.78 m deep), which the
UR10e robots (husky1, mir1) take since pick.py allows 0.85 m deep boxes, and D-006 (2 kg, 0.4 x 0.5 m): "a box we
can carry" from there is any of the last three. C-004 is 8 kg on level 1: the UR10e does not reach level 1 and the
jackal's UR3e lifts 3 kg, so no robot takes it. C-107 is off the racks, 8 kg: only the UR10e robots lift it.
"""

from benchmarks.expectations.model import CARRIERS, UR10E, Expectation
from benchmarks.scenarios.ladder import TEXTS

A, D, C004, C107 = "box_a_037", "box_d_006", "box_c_004", "box_c_107"
D003, D005 = "box_d_003", "box_d_005"
TOO_BIG_ON_D1 = ("box_d_001",)
TO_DOCK = Expectation(deliveries=((A, "dock"),), eligible={A: CARRIERS})

BY_KIND = {
    "S1": TO_DOCK,
    "S2": TO_DOCK,
    "S3": Expectation(
        choice=(D, D003, D005),
        deliveries=((D, "dock"),),
        forbidden=TOO_BIG_ON_D1,
        eligible={D: CARRIERS, D003: UR10E, D005: UR10E},
    ),
    "S4": Expectation(
        deliveries=((C107, "dock"),),
        forbidden=(C004,),
        eligible={C107: UR10E},
    ),
    "S6": Expectation(
        deliveries=((A, D), (D, A)),
        exchange=((A, D), (D, A)),
        eligible={A: CARRIERS, D: CARRIERS},
    ),
    "S7": Expectation(
        deliveries=((A, "dock"),), forbidden=(C004,), rejected=(C004,), eligible={A: CARRIERS}
    ),
    "S8": Expectation(
        choice=(A, D), deliveries=((A, "dock"),), eligible={A: CARRIERS, D: CARRIERS}
    ),
    "S9": Expectation(
        deliveries=((A, "dock"), (D, "dock")),
        forbidden=TOO_BIG_ON_D1,
        inspection=("dock", D),
        forced={"inspection": "jackal1"},
        eligible={A: CARRIERS, D: CARRIERS},
        three_way=True,
    ),
}
LADDER_EXPECTATIONS = {
    f"{kind}_{n}": BY_KIND[kind] for kind, texts in TEXTS.items() for n in range(1, len(texts) + 1)
}
# S5 is the three C5 easy cases with two kinds of waiting
KINDS = {kind: [f"{kind}_{n}" for n in range(1, len(texts) + 1)] for kind, texts in TEXTS.items()}
KINDS["S5"] = ["EASY_PARALLEL", "EASY_PARALLEL_TRUCK_GATE", "EASY_SEQUENTIAL"]
