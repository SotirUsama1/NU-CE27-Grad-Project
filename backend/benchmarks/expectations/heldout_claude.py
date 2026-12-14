"""Expectations of Claude's C6 held-out set (scenarios/heldout_claude_texts.py), written before any run.

Carriers, Peter's fleet: level 2 A-021/032/042/111, D-054/056, floor B-152/155: husky1, mir1 (UR10e); level 1
A-013, D-017: jackal1. Nobody: D-061 (wide), D-062, D-018/020/027 (heavy, level 1), A-003, A-012 (level 5); D-062
and A-012 replaced D-054 and A-002 on 2026-12-12. Rack D3-1 level 2: D-054/056/061; D2-0 level 1: D-017/018/020/027.
"""

from benchmarks.expectations.model import CARRIERS, UR10E, Expectation
from benchmarks.scenarios.heldout_claude_texts import TEXTS

A021, A032, A042, A111 = "box_a_021", "box_a_032", "box_a_042", "box_a_111"
A013, D017, D056, B152, B155 = "box_a_013", "box_d_017", "box_d_056", "box_b_152", "box_b_155"
A003, A012, D054, D061, D062 = "box_a_003", "box_a_012", "box_d_054", "box_d_061", "box_d_062"
SCOUT, NOT_A003 = {"inspection": "jackal1"}, {"forbidden": (A003,), "rejected": (A003,)}


def to(box: str, place: str, **extra) -> Expectation:
    return Expectation(deliveries=((box, place),), eligible={box: CARRIERS}, **extra)


def d3_any(
    **extra,
) -> Expectation:  # "a box we can lift from rack D3-1 level 2": never D-061 (wide)
    eligible = {D056: CARRIERS, D054: UR10E, **extra.pop("eligible", {})}
    return Expectation(choice=(D056, D054), forbidden=(D061,), eligible=eligible, **extra)


def jackal_to(box: str, place: str, **extra) -> Expectation:
    return Expectation(
        deliveries=((box, place),), forced={box: "jackal1"}, eligible={box: ("jackal1",)}, **extra
    )


BY_CASE = {
    "S1": (to(A042, "staging"), to(B155, "zone_b"), jackal_to(A013, "dock")),
    "S2": (to(D056, "dock"), to(A111, "dock"), to(A032, "home")),
    "S3": (
        d3_any(deliveries=((D056, "dock"),)),
        jackal_to(D017, "staging", forbidden=("box_d_018", "box_d_020", "box_d_027")),
    ),
    "S4": (to(D056, "dock", forbidden=(D062,)), to(A042, "dock", forbidden=(A012,))),
    "S5": (
        Expectation(
            deliveries=((B152, "staging"),),
            start_after=(A021, B152),
            forced={"inspection": "jackal1"},
            eligible={B152: CARRIERS},
        ),
        Expectation(
            deliveries=((A042, "dock"), (D056, "staging")),
            inspection=("staging", D056),
            forced={"inspection": "jackal1"},
            eligible={A042: CARRIERS, D056: CARRIERS},
            three_way=True,
        ),
    ),
    "S6": tuple(
        Expectation(
            deliveries=((a, b), (b, a)),
            exchange=((a, b), (b, a)),
            eligible={a: CARRIERS, b: CARRIERS},
        )
        for a, b in ((A032, A042), (D056, A111))
    ),
    "S7": (
        to(A042, "staging", forbidden=(D062,), rejected=(D062,)),
        to(A111, "dock", **NOT_A003),
    ),
    "S8": (
        Expectation(
            choice=(A032, D056),
            deliveries=((A032, "dock"),),
            eligible={A032: CARRIERS, D056: CARRIERS},
        ),
        Expectation(
            choice=(B152, B155),
            deliveries=((B152, "zone_c"),),
            eligible={B152: CARRIERS, B155: CARRIERS},
        ),
    ),
    "S9": (
        d3_any(
            deliveries=((D056, "dock"), (A042, "staging")),
            inspection=("staging", A042),
            forced={"inspection": "jackal1"},
            eligible={A042: CARRIERS},
            three_way=True,
        ),
        to(A042, "dock", inspection=("dock", A042), forced=SCOUT, **NOT_A003),
    ),
}
HELDOUT_CLAUDE_EXPECTATIONS = {
    f"HC_{kind}_{n}": BY_CASE[kind][n - 1]
    for kind, texts in TEXTS.items()
    for n in range(1, len(texts) + 1)
}
HELDOUT_CLAUDE_KINDS = {
    kind: [f"HC_{kind}_{n}" for n in range(1, len(texts) + 1)] for kind, texts in TEXTS.items()
}
