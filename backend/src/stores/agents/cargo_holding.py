"""Boxes one robot would have to hold at once (C7 US2, plan D4): a plan needs enough carriers in service for them.

A segment is one trip of a cargo group: its steps up to and including a WAIT_FOR_UNLOAD, with a WAIT_FOR_LOAD in
it. From its first step to its unload its robot takes no other box (US1). Segment S1 waits on S2 when a step of
S2 must finish before S1's unload but not before S1's first step: S2 then has to move, by another robot, while
S1's robot holds its box. The dispatcher starts trips in its order (the validator's), so a wait counts only when
S1 can start before S2, or when S2 waits on S1 too (a cycle: an exchange, X to Y's spot and Y to X's; a free spot
in between breaks it). S and every segment it reaches through such waits may be held at once: they need as many
different robots in service, each one able to run its segment.
"""

from __future__ import annotations

from stores.agents.cargo_segments import Segment, counted, reach, segments, waits


def _matched(segs: list[Segment], group: set[int]) -> bool:
    """Kuhn's algorithm: can each segment in ``group`` get its own robot?"""
    owner: dict[str, int] = {}

    def assign(i: int, tried: set[str]) -> bool:
        for robot in sorted(segs[i].robots - tried):
            tried.add(robot)
            if robot not in owner or assign(owner[robot], tried):
                owner[robot] = i
                return True
        return False

    return all(assign(i, set()) for i in sorted(group))


def label(box: str) -> str:
    return box.removeprefix("box_").upper().replace("_", "-")


def _reason(segs: list[Segment], start: int, group: set[int], edges) -> str:
    robots = sorted(set().union(*(segs[i].robots for i in group)))
    now = f"only {', '.join(robots)} can now" if robots else "none can now"
    cycle = sorted(i for i in group if i in set().union(*(reach(j, edges) for j in edges[i])))
    if cycle:
        boxes = " and ".join(label(segs[i].box) for i in cycle)
        what = (
            f"Swapping {boxes}" if len(cycle) == 2 else f"Moving {boxes} around each other's spots"
        )
        return f"{what} needs {len(cycle)} robots that can carry them at once, or a free spot in between; {now}."
    held, other = label(segs[start].box), label(segs[min(edges[start])].box)
    return (
        f"The robot that picks {held} would hold it while waiting for {other} to be moved; {now}: "
        f"make {held}'s pick wait until {other} is put down."
    )


def holding_errors(groups, ordered, ancestors, eligible, active, settled) -> list[str]:
    """groups: affinity group -> steps in order; ordered: the validator's step order."""
    segs = segments(groups, eligible, active, settled)
    edges = counted(segs, waits(segs, ancestors), {key: n for n, key in enumerate(ordered)})
    errors, seen = [], set()
    for start in range(len(segs)):
        group = reach(start, edges)
        key = frozenset(group)
        if len(group) < 2 or key in seen or any(not segs[i].robots for i in group):
            continue
        seen.add(key)
        if not _matched(segs, group):
            errors.append(_reason(segs, start, group, edges))
    return errors
