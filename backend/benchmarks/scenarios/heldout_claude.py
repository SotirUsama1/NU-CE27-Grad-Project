"""Scenarios of Claude's C6 held-out set (texts in heldout_claude_texts.py): goals, orderings, faults; opt-in.

Case ids are HC_<kind>_<n>. A-013 and D-017 sit on shelf level 1, which only jackal1 reaches, so jackal1 carries
them.
"""

from benchmarks.scenarios.heldout_claude_texts import TEXTS
from benchmarks.scenarios.ladder_f5 import PICK_FAILS
from benchmarks.scenarios.model import Goal, Scenario, deliver, inspect, load, unload

A021, A032, A042, A111 = "box_a_021", "box_a_032", "box_a_042", "box_a_111"
A013, D017, D056, B152, B155 = "box_a_013", "box_d_017", "box_d_056", "box_b_152", "box_b_155"


def by_jackal(item: str, node: str) -> tuple[Goal, Goal]:
    return Goal("WAIT_FOR_LOAD", item, item, "jackal"), Goal(
        "WAIT_FOR_UNLOAD", node, item, "jackal"
    )


def move(item: str, node: str) -> tuple[Goal, Goal]:
    return load(item), unload(item, node)


GOALS = {
    "S1": (move(A042, "staging"), move(B155, "zone_b"), by_jackal(A013, "dock")),
    "S2": (move(D056, "dock"), move(A111, "dock"), move(A032, "home")),
    "S3": (move(D056, "dock"), by_jackal(D017, "staging")),
    "S4": (move(D056, "dock"), move(A042, "dock")),
    "S5": (
        (inspect(A021), *move(B152, "staging")),
        (inspect("staging"), unload(A042, "dock"), unload(D056, "staging")),
    ),
    "S6": (
        (load(A032), load(A042), unload(A032, A042), unload(A042, A032)),
        (load(D056), load(A111), unload(D056, A111), unload(A111, D056)),
    ),
    "S7": (move(A042, "staging"), move(A111, "dock")),
    "S8": ((deliver("dock"),), (deliver("zone_c"),)),
    "S9": (
        (inspect("staging"), *move(A042, "staging"), unload(D056, "dock")),
        (inspect("dock"), *move(A042, "dock")),
    ),
}
DEPENDS = {
    "S5": (
        ((inspect(A021), Goal("NAVIGATE_TO", B152, robot_type="husky")),),
        ((inspect("staging"), unload(D056, "staging")),),
    ),
    "S6": (
        ((load(A042), unload(A032, A042)), (load(A032), unload(A042, A032))),
        ((load(A111), unload(D056, A111)), (load(D056), unload(A111, D056))),
    ),
    "S9": (
        ((inspect("staging"), unload(A042, "staging")),),
        ((inspect("dock"), unload(A042, "dock")),),
    ),
}
PARALLEL = {"S5": (2, 3), "S6": (2, 2), "S9": (3, 2)}


def scenario(kind: str, n: int) -> Scenario:
    return Scenario(
        f"HC_{kind}_{n}",
        TEXTS[kind][n - 1],
        GOALS[kind][n - 1],
        DEPENDS[kind][n - 1] if kind in DEPENDS else (),
        parallel_robots=PARALLEL[kind][n - 1] if kind in PARALLEL else 1,
        expected="COMPLETED_PARTIAL" if kind == "S7" or (kind, n) == ("S9", 2) else "COMPLETED",
        fault=PICK_FAILS if kind == "S8" else None,
        opt_in=True,
    )


HELDOUT_CLAUDE_SCENARIOS = tuple(
    scenario(kind, n) for kind, texts in TEXTS.items() for n in range(1, len(texts) + 1)
)
