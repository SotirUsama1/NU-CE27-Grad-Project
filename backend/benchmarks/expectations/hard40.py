"""The one right answer of each hard mission (docs/plans/hard-40.md), written before any run: where the boxes
end, in which order, or why the mission must be rejected. Judged by benchmarks/evaluate/final_boxes.py."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Answer:
    final: tuple[tuple[str, str], ...] = ()  # (box, node it ends at)
    pools: tuple[tuple[int, tuple[str, ...], str], ...] = ()  # exactly n of these boxes at the node
    order: tuple[tuple[str, str], ...] = ()  # the first box is put down before the second one is
    pick_after: tuple[tuple[str, str], ...] = ()  # second box's pick starts after the first is put
    held: tuple[str, ...] = ()  # picked, and still on its robot at the end
    ends: tuple[str, ...] = ("COMPLETED", "COMPLETED_PARTIAL")  # ESCALATED: a person is called
    reject: tuple[str, ...] = ()  # rejected, and the reason names one of these


def to(node: str, *boxes: str, **extra) -> Answer:
    return Answer(final=tuple((box, node) for box in boxes), **extra)


def swap(*pairs: tuple[str, str]) -> tuple[tuple[str, str], ...]:
    return tuple(move for a, b in pairs for move in ((a, b), (b, a)))


def box(label: str) -> str:
    return f"box_{label.lower().replace('-', '_')}"


A021, A032, A037, A042, A043 = map(box, ("A-021", "A-032", "A-037", "A-042", "A-043"))
D006, D017, D033, D038, D114, D129 = map(
    box, ("D-006", "D-017", "D-033", "D-038", "D-114", "D-129")
)
C086, C104 = box("C-086"), box("C-104")
A30 = tuple(map(box, ("A-048", "A-052", "A-054", "A-060")))  # rack A3-0 level 2
A31 = tuple(map(box, ("A-066", "A-068", "A-076", "A-079")))  # rack A3-1 level 2
A21 = (A032, A037, A042, A043)  # rack A2-1 level 2
FIXED = Answer(reject=("fixed", "static", "cannot be moved", "no robot", "ثابت"))
CLASH = ("contradict", "conflict", "تناقض", "متناقض", "تعارض")
VAGUE = ("unclear", "ambiguous", "specif", "which", "مش واضح", "غير واضح", "محدد")

ANSWERS = {
    "H01": Answer(final=swap((A037, D006), (A042, D038))),
    "H02": Answer(final=swap((A032, D006), (A037, D038), (A042, D114))),
    "H03": Answer(final=((A037, D006), (D006, A042), (A042, A037))),
    "H04": Answer(final=((D114, A021), (A021, "dock"))),
    "H05": Answer(final=(*swap((A032, A043)), (D006, "dock"))),
    "H06": FIXED,
    "H07": Answer(pools=((3, A31, "staging"),)),
    "H08": to("zone_b", *A30),
    "H09": Answer(reject=("only 6", "only six", "6 ", "six", "enough", "ستة", "كفاية", "فقط")),
    "H10": to("dock", C086, C104),
    "H11": Answer(pools=((2, A21, "dock"), (2, A21, "staging"))),
    "H12": to("dock", A037, D006, A042, order=((A037, D006), (D006, A042))),
    "H13": to("dock", A032, A042, D038, order=((A032, A042), (A032, D038))),
    "H14": to("dock", D006, A037, order=((D006, A037),)),
    "H15": to("dock", C104, C086, pick_after=((C104, C086),)),
    "H16": to("dock", D006, A037, A042, order=((D006, A037), (A037, A042))),
    "H17": to("zone_c", A037),
    "H18": Answer(reject=("occupied", "not free", "not empty", "مش فاضي", "مشغول", "ليس فارغ")),
    "H19": to("dock", A042),
    "H20": to("zone_c", A037),
    "H21": to("dock", A037),
    "H22": to("staging", A032, A042, A043),
    "H23": to("dock", C086, C104, D006, D017, D033, D038, D114, D129),
    "H24": to("dock", D017, D033, D114, D129),
    "H25": to("staging", D038),
    "H26": to("zone_c", A037),
    "H27": Answer(pools=((1, (A032, A042), "dock"),)),
    "H28": to("dock", A037),
    "H29": Answer(final=((A037, D006),), held=(D006,), ends=("ESCALATED",)),
    "H30": Answer(held=(A037,), ends=("ESCALATED",)),
    "H31": to("dock", A037),
    "H32": Answer(reject=("kitchen", "مطبخ")),
    "H33": Answer(reject=("999",)),
    "H34": Answer(reject=("president", "warehouse", "رئيس", "مخزن", "مستودع")),
    "H35": FIXED,
    "H36": Answer(reject=("one box", "both", "same spot", "same slot", "free spot", "صندوق واحد")),
    "H37": Answer(reject=(*VAGUE, "هناك", "which box", "أي صندوق", "أيّ صندوق")),
    "H38": Answer(reject=(*CLASH, "stay", "مكانه")),
    "H39": Answer(reject=(*VAGUE, "how many", "number", "عدد")),
    "H40": Answer(reject=(*CLASH, "empty", "فاضية", "فارغة")),
}
