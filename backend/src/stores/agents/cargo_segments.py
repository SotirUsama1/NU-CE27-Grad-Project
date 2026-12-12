"""Trips of the cargo groups and the waits between them, for cargo_holding (C7 US2, plan D4)."""

from __future__ import annotations

from dataclasses import dataclass

LOAD, UNLOAD = "WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD"


def cargo_group(step: dict) -> tuple[str, str]:
    """A DAG step's cargo group: its affinity group, else the step alone (one robot does a group)."""
    if step.get("affinity_group") is not None:
        return "group", step["affinity_group"]
    return "step", step["step_key"]


@dataclass(frozen=True)
class Segment:
    box: str
    keys: tuple[str, ...]  # in order: keys[0] is the first step, keys[-1] the unload
    robots: frozenset[str]  # robots in service that can run every step of it


def segments(groups, eligible, active, settled) -> list[Segment]:
    """groups: affinity group -> its steps in order (DAGStepSpec). A trip already put down is left out; a trip
    a robot has started can only be that robot's."""
    found = []
    for steps in groups.values():
        trip: list = []
        for step in steps:
            trip.append(step)
            if step.primitive_type != UNLOAD:
                continue
            loads = [s for s in trip if s.primitive_type == LOAD]
            keys = tuple(s.step_key for s in trip)
            trip = []
            if not loads or keys[-1] in settled:
                continue
            started = {settled[key] for key in keys if settled.get(key)}
            robots = set(started) if started else active.intersection(*(eligible[k] for k in keys))
            found.append(
                Segment(
                    str(loads[0].params.get("item") or loads[0].target_node),
                    keys,
                    frozenset(robots),
                )
            )
    return found


def waits(segs: list[Segment], ancestors: dict[str, set[str]]) -> dict[int, set[int]]:
    out: dict[int, set[int]] = {i: set() for i in range(len(segs))}
    for i, held in enumerate(segs):
        open_ = ancestors[held.keys[-1]] - ancestors[held.keys[0]] - {held.keys[0]}
        out[i] = {j for j, other in enumerate(segs) if i != j and open_.intersection(other.keys)}
    return out


def counted(
    segs: list[Segment], raw: dict[int, set[int]], position: dict[str, int]
) -> dict[int, set[int]]:
    first = [position[seg.keys[0]] for seg in segs]
    return {i: {j for j in raw[i] if first[i] < first[j] or i in reach(j, raw)} for i in raw}


def reach(start: int, edges: dict[int, set[int]]) -> set[int]:
    seen, todo = {start}, [start]
    while todo:
        for nxt in edges[todo.pop()] - seen:
            seen.add(nxt)
            todo.append(nxt)
    return seen
