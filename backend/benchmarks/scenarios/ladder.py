"""C6 dev texts of the scenario ladder (docs/plans/C6-planning-v2, US4): three wordings per kind, opt-in.

Written by the developer, so they tune nothing: the held-out set (F4) is written by others. Expectations are in
benchmarks/expectations/ladder.py and never reach a prompt. S5 reuses EASY_PARALLEL, EASY_PARALLEL_TRUCK_GATE
and EASY_SEQUENTIAL; S7 and S8 are in ladder_f5.py.
"""

from benchmarks.scenarios.ladder_f5 import PICK_FAILS, S7, S8
from benchmarks.scenarios.model import Scenario, deliver, inspect, load, unload

A, D, C107 = "box_a_037", "box_d_006", "box_c_107"
TO_DOCK = (load(A), unload(A, "dock"))

S1 = (
    "Move box A-037 to the shipping dock conveyor.",
    "Take A-037 to the dock.",
    "Bring box A-037 over to the shipping dock conveyor, please.",
)
S2 = (
    "ودّي الصندوق A-037 على الـ shipping dock conveyor.",
    "The dock is waiting for A-037, bring it there.",
    "A-037 -> dock conveyor asap",
)
S3 = (
    "Take a box we can carry from level 2 of rack D1-0 to the delivery truck.",
    "One box from rack D1-0, level 2, has to go to the truck: pick one the fleet can lift.",
    "Load the delivery truck with any box from shelf level 2 of rack D1-0 that our robots can handle.",
)
S4 = (
    "The delivery truck needs one of C-001 or C-107; pick the one we can handle.",
    "Either C-001 or C-107 must go to the truck. Send whichever our robots can carry.",
    "Ship C-001 or C-107 (only one) to the delivery truck, choosing the box the fleet is able to move.",
)
S6 = (
    "Swap the places of A-037 and D-006.",
    "Exchange A-037 and D-006: each box goes to the shelf spot of the other.",
    "Put A-037 where D-006 is and D-006 where A-037 is.",
)
S9 = (
    (
        "Send a box we can carry from level 2 of rack D1-0 to the delivery truck, and A-037 to the shipping dock "
        "conveyor at the same time. Have a scout check the truck; the truck box may be collected now, but its "
        "loaded trip waits for the check."
    ),
    (
        "At once: A-037 to the dock, and one liftable box from rack D1-0 level 2 to the truck. A scout checks the "
        "truck first, and the robot with the truck box drives there loaded only after that check."
    ),
    (
        "Two shipments in parallel. One: A-037 to the shipping dock conveyor. Two: whichever box on level 2 of rack "
        "D1-0 the fleet can lift, to the delivery truck, collected right away but carried to the truck only once a "
        "scout has checked the truck."
    ),
)
GOALS = {
    "S1": TO_DOCK,
    "S2": TO_DOCK,
    "S3": (load(D), unload(D, "dock")),
    "S4": (load(C107), unload(C107, "dock")),
    "S6": (load(A), load(D), unload(A, D), unload(D, A)),
    "S7": TO_DOCK,
    "S8": (deliver("dock"),),  # A-037 or D-006
    "S9": (inspect("dock"), *TO_DOCK, unload(D, "dock")),
}
TEXTS = {"S1": S1, "S2": S2, "S3": S3, "S4": S4, "S6": S6, "S7": S7, "S8": S8, "S9": S9}
PARALLEL = {"S6": 2, "S9": 3}
# (a, b): b must not start before a is done (runtime check)
DEPENDS = {
    "S6": ((load(D), unload(A, D)), (load(A), unload(D, A))),
    "S9": ((inspect("dock"), unload(D, "dock")),),
}

LADDER_SCENARIOS = tuple(
    Scenario(
        f"{kind}_{n}",
        text,
        GOALS[kind],
        DEPENDS.get(kind, ()),
        parallel_robots=PARALLEL.get(kind, 1),
        expected="COMPLETED_PARTIAL" if kind == "S7" else "COMPLETED",
        fault=PICK_FAILS if kind == "S8" else None,
        opt_in=True,
    )
    for kind, texts in TEXTS.items()
    for n, text in enumerate(texts, 1)
)
