"""Where a plan puts a box down for a while: not close to a spot it still has to reach.

H03 in Gazebo, 2026-12-24: husky1 put A-042 down at home, 1.1 m from A-037's spot, its next pick; Nav2 found no path
to it and no way round, and the mission ended.

Known limit, accepted: the arm lifts a box off the floor by its top and puts only side-held boxes on a shelf, so a
box put down here does not get back onto a shelf in Gazebo (H03, second run); sim_mock does not show it.
"""

from __future__ import annotations

import math

from stores.agents.compact.expand import SLOT
from stores.agents.compact.schema import CompactPlan

NEAR_M = 2.5  # a box on the floor this close to a shelf's spot can close the way to it
OPEN_TYPES = ("dock", "zone", "home")  # the named places a plan may put a box down at


def distance(nodes: dict, one: str, two: str) -> float:
    a, b = nodes.get(one), nodes.get(two)
    return math.dist((a["x"], a["y"]), (b["x"], b["y"])) if a and b else math.inf


def open_places(nodes: dict, taken: frozenset[str] = frozenset()) -> list[str]:
    """Named places with no box spot within NEAR_M: a box there closes no aisle."""
    boxes = [name for name, node in nodes.items() if node["type"] == "box"]
    return [
        name
        for name, node in nodes.items()
        if node["type"] in OPEN_TYPES
        and name not in taken
        and all(distance(nodes, name, box) >= NEAR_M for box in boxes)
    ]


def in_the_way_errors(plan: CompactPlan, nodes: dict) -> list[str]:
    errors = []
    for n, step in enumerate(plan.steps):
        again = next(
            (m for m, s in enumerate(plan.steps) if m > n and (s.do, s.box) == ("PICK", step.box)),
            None,
        )
        if step.do != "PLACE" or again is None or step.at.startswith(SLOT):
            continue
        needed = {
            (s.at or "").removeprefix(SLOT) if s.do == "PLACE" else s.box
            for s in plan.steps[n + 1 : again]
        }
        close = sorted(b for b in needed if b != step.at and distance(nodes, step.at, b) < NEAR_M)
        if close:
            errors.append(
                f"PLACE {step.id!r} puts {step.box} down at {step.at}, right in front of {', '.join(close)}, which "
                f"the plan still has to reach; put it at {' or '.join(open_places(nodes)) or 'another place'}."
            )
    return errors
