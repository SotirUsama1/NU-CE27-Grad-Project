"""What a planning case must show: the deliveries, orderings, rejections and robots that make it correct."""

from __future__ import annotations

from dataclasses import dataclass, field

HUSKIES = ("husky1", "husky2")


@dataclass(frozen=True)
class Expectation:
    deliveries: tuple[tuple[str, str], ...] = ()  # (box node, destination node), exactly these
    forbidden: tuple[str, ...] = ()  # boxes that must not be picked up or delivered
    inspection: tuple[str, str] | None = (
        None  # (node, box whose loaded trip must wait for the inspection)
    )
    forced: dict[str, str] = field(default_factory=dict)  # role -> robot the capabilities force
    three_way: bool = False  # requested parallelism: three robots at once
    reject_box: str | None = None  # expected reasoned rejection naming this box ...
    reject_terms: tuple[str, ...] = ()  # ... and one of these (the measured unmet constraint)
    # (inspection node, box): the box's robot may start NO work (its first navigation included) before the
    # inspection completes; the inspection runs on its own scout group (EASY_SEQUENTIAL)
    start_after: tuple[str, str] | None = None
    # (box, spot): the box goes onto the spot of the box that stood there, only after that box is picked (C6 S6)
    exchange: tuple[tuple[str, str], ...] = ()
    rejected: tuple[str, ...] = ()  # boxes the plan must leave out and name in "rejected" (C6 S7)
    # one of these boxes, whichever the plan moves, replaces the first box of deliveries (C6 S8)
    choice: tuple[str, ...] = ()
    eligible: dict[str, tuple[str, ...]] = field(
        default_factory=dict
    )  # box -> robots allowed to carry it

    @property
    def finished(self) -> str:
        """The mission status a correct run ends in: COMPLETED_PARTIAL when boxes are left out on purpose."""
        return "COMPLETED_PARTIAL" if self.rejected else "COMPLETED"
