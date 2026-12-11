"""Capability cards: what each robot of the fleet is built to do, in plain words (C6 US9 AC1, T012d).

Generated from data/fleet_specs.json (helpers.fleet), so the cards change only when the fleet does: they belong
to the fixed system message and keep it byte-identical across missions.
"""

from __future__ import annotations

from typing import Any

from helpers.fleet import fleet_catalog
from helpers.fleet_parts import ARM, CARRY, INSPECT

CARDS_HEADER = """What each robot is built to do (the system still picks the robot; use this only to judge whether a box
can be moved at all):"""


def _num(value: float) -> str:
    return f"{value:g}"


def _boxes(specs: dict[str, Any]) -> str:
    levels = " or ".join(str(level) for level in specs["shelf_levels"])
    size = specs["max_shelf_box_m"]
    return (
        f"PICK and PLACE boxes up to {_num(specs['max_payload_kg'])} kg; from a rack shelf only at level {levels},"
        f" at most {_num(size['depth'])} m deep and {_num(size['width'])} m wide; boxes not on a shelf: mass only"
    )


def card(robot_id: str, profile: dict[str, Any]) -> str:
    """One line, e.g. "husky2: PICK and PLACE boxes up to 5 kg; ...; no INSPECT"."""
    caps = set(profile["capabilities"])
    specs = profile["specs"]
    if {CARRY, ARM} <= caps:
        moves = _boxes(specs)
    elif CARRY in caps:
        moves = f"carries up to {_num(specs['max_payload_kg'])} kg but has no arm: no PICK or PLACE"
    else:
        moves = "no PICK or PLACE"
    return f"- {robot_id}: {moves}; {'INSPECT places' if INSPECT in caps else 'no INSPECT'}"


def capability_cards() -> str:
    """The header and one card per robot of the catalog, in robot id order."""
    catalog = fleet_catalog()
    return "\n".join([CARDS_HEADER, *(card(robot, catalog[robot]) for robot in sorted(catalog))])
