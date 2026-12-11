"""Where the boxes are now, replayed from the completed loads and unloads (C6 US9 AC3, T012b).

The backend never moves a box in the catalog: a box starts on its catalog spot (its own node id), a completed
WAIT_FOR_LOAD puts it on the robot that ran it, and a completed WAIT_FOR_UNLOAD puts it down at that task's
target node. A catalog spot is free while no box stands on it. sim_mock and Gazebo both complete these tasks,
so the same replay serves both; Gazebo reading the Sim itself is phase L.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from helpers.box_catalog import LOAD, box_catalog, find_box, load_box


@dataclass
class LiveState:
    """held: robot -> boxes it holds, first loaded first. moved: box -> node it was put down at, off its own
    spot. free_spots: catalog spots no box stands on, sorted."""

    held: dict[str, list[str]] = field(default_factory=dict)
    moved: dict[str, str] = field(default_factory=dict)
    free_spots: list[str] = field(default_factory=list)

    def holder(self, box: str) -> str | None:
        return next((robot for robot, boxes in self.held.items() if box in boxes), None)


def _unloaded(held: list[str], item: object) -> str | None:
    """The box an unload puts down: the one its params.item names when the robot holds it, else the last one
    it loaded; None when the robot holds nothing."""
    named = find_box(item)
    if named is not None and named[0] in held:
        return named[0]
    return held[-1] if held else None


def replay(moves: list[dict[str, Any]]) -> LiveState:
    """moves: completed WAIT_FOR_LOAD / WAIT_FOR_UNLOAD rows ({robot, primitive_type, target_node, params}) in
    the order they were completed."""
    spots = set(box_catalog())
    place: dict[str, str | None] = {box: box for box in spots}  # None while a robot holds it
    held: dict[str, list[str]] = {}
    for move in moves:
        boxes = held.setdefault(move["robot"], [])
        if move["primitive_type"] == LOAD:
            loaded = load_box(move)
            if loaded is None:
                continue
            for other in held.values():  # a box is on one robot at most
                if loaded[0] in other:
                    other.remove(loaded[0])
            boxes.append(loaded[0])
            place[loaded[0]] = None
            continue
        box = _unloaded(boxes, (move.get("params") or {}).get("item"))
        if box is not None:
            boxes.remove(box)
            place[box] = move["target_node"]
    standing = {node for node in place.values() if node is not None}
    return LiveState(
        held={robot: boxes for robot, boxes in held.items() if boxes},
        moved={box: node for box, node in place.items() if node is not None and node != box},
        free_spots=sorted(spots - standing),
    )
