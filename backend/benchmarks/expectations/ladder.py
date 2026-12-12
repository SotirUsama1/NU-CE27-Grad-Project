"""Expectations of the C6 ladder dev texts (benchmarks/scenarios/ladder.py); never fed to the system under test.

Rack D1-0 level 2 holds D-001 (0.85 m wide), D-003 and D-005 (0.78 m deep), which no arm takes, and D-006
(2 kg, 0.4 x 0.5 m): "a box we can carry" from there is D-006. C-001 sits 0.78 m deep; C-107 is off the racks,
8 kg, so only husky1 (10 kg) lifts it.
"""

from benchmarks.expectations.model import HUSKIES, Expectation
from benchmarks.scenarios.ladder import TEXTS

A, D, C001, C107 = "box_a_037", "box_d_006", "box_c_001", "box_c_107"
TOO_BIG_ON_D1 = ("box_d_001", "box_d_003", "box_d_005")
TO_DOCK = Expectation(deliveries=((A, "dock"),), eligible={A: HUSKIES})

BY_KIND = {
    "S1": TO_DOCK,
    "S2": TO_DOCK,
    "S3": Expectation(deliveries=((D, "dock"),), forbidden=TOO_BIG_ON_D1, eligible={D: HUSKIES}),
    "S4": Expectation(
        deliveries=((C107, "dock"),),
        forbidden=(C001,),
        forced={C107: "husky1"},
        eligible={C107: ("husky1",)},
    ),
    "S6": Expectation(
        deliveries=((A, D), (D, A)),
        exchange=((A, D), (D, A)),
        eligible={A: HUSKIES, D: HUSKIES},
    ),
    "S7": Expectation(
        deliveries=((A, "dock"),), forbidden=(C001,), rejected=(C001,), eligible={A: HUSKIES}
    ),
    "S8": Expectation(choice=(A, D), deliveries=((A, "dock"),), eligible={A: HUSKIES, D: HUSKIES}),
    "S9": Expectation(
        deliveries=((A, "dock"), (D, "dock")),
        forbidden=TOO_BIG_ON_D1,
        inspection=("dock", D),
        forced={"inspection": "jackal1"},
        eligible={A: HUSKIES, D: HUSKIES},
        three_way=True,
    ),
}
LADDER_EXPECTATIONS = {
    f"{kind}_{n}": BY_KIND[kind] for kind, texts in TEXTS.items() for n in range(1, len(texts) + 1)
}
# S5 is the three C5 easy cases with two kinds of waiting
KINDS = {kind: [f"{kind}_{n}" for n in range(1, len(texts) + 1)] for kind, texts in TEXTS.items()}
KINDS["S5"] = ["EASY_PARALLEL", "EASY_PARALLEL_TRUCK_GATE", "EASY_SEQUENTIAL"]
