"""Expectations of Claude's C6 held-out set (scenarios/heldout_claude_texts.py), written before any run.

Carriers (compact/carriers.py): A-021, A-032, A-042, A-111, D-056 (level 2), B-152, B-155 (floor): a husky;
A-013, D-017 (level 1): jackal1 only. Nobody: D-054 (deep), D-061 (wide), D-018/020/027 (heavy, level 1),
A-002 (level 3), A-003 (level 5). Rack D3-1 level 2: D-054, D-056, D-061; D2-0 level 1: D-017/018/020/027.
"""

from benchmarks.expectations.model import HUSKIES, Expectation
from benchmarks.scenarios.heldout_claude_texts import TEXTS

A021, A032, A042, A111 = "box_a_021", "box_a_032", "box_a_042", "box_a_111"
A013, D017, D056, B152, B155 = "box_a_013", "box_d_017", "box_d_056", "box_b_152", "box_b_155"
A002, A003, D054, D061 = "box_a_002", "box_a_003", "box_d_054", "box_d_061"
JACKAL = ("jackal1",)


def to(box: str, place: str, **extra) -> Expectation:
    return Expectation(deliveries=((box, place),), eligible={box: HUSKIES}, **extra)


def jackal_to(box: str, place: str, **extra) -> Expectation:
    return Expectation(
        deliveries=((box, place),), forced={box: "jackal1"}, eligible={box: JACKAL}, **extra
    )


BY_CASE = {
    "S1": (to(A042, "staging"), to(B155, "zone_b"), jackal_to(A013, "dock")),
    "S2": (to(D056, "dock"), to(A111, "dock"), to(A032, "home")),
    "S3": (
        to(D056, "dock", forbidden=(D054, D061)),
        jackal_to(D017, "staging", forbidden=("box_d_018", "box_d_020", "box_d_027")),
    ),
    "S4": (to(D056, "dock", forbidden=(D054,)), to(A042, "dock", forbidden=(A002,))),
    "S5": (
        Expectation(
            deliveries=((B152, "staging"),),
            start_after=(A021, B152),
            forced={"inspection": "jackal1"},
            eligible={B152: HUSKIES},
        ),
        Expectation(
            deliveries=((A042, "dock"), (D056, "staging")),
            inspection=("staging", D056),
            forced={"inspection": "jackal1"},
            eligible={A042: HUSKIES, D056: HUSKIES},
            three_way=True,
        ),
    ),
    "S6": tuple(
        Expectation(
            deliveries=((a, b), (b, a)),
            exchange=((a, b), (b, a)),
            eligible={a: HUSKIES, b: HUSKIES},
        )
        for a, b in ((A032, A042), (D056, A111))
    ),
    "S7": (
        to(A042, "staging", forbidden=(D054,), rejected=(D054,)),
        to(A111, "dock", forbidden=(A003,), rejected=(A003,)),
    ),
    "S8": (
        Expectation(
            choice=(A032, D056),
            deliveries=((A032, "dock"),),
            eligible={A032: HUSKIES, D056: HUSKIES},
        ),
        Expectation(
            choice=(B152, B155),
            deliveries=((B152, "zone_c"),),
            eligible={B152: HUSKIES, B155: HUSKIES},
        ),
    ),
    "S9": (
        Expectation(
            deliveries=((A042, "staging"), (D056, "dock")),
            forbidden=(D054, D061),
            inspection=("staging", A042),
            forced={"inspection": "jackal1"},
            eligible={A042: HUSKIES, D056: HUSKIES},
            three_way=True,
        ),
        to(
            A042,
            "dock",
            forbidden=(A003,),
            rejected=(A003,),
            inspection=("dock", A042),
            forced={"inspection": "jackal1"},
        ),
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
