"""Boxes one robot would have to hold at once (C7 US2, plan D4): a plan needs enough carriers in service for them.

A segment is one trip of a cargo group: its steps up to and including a WAIT_FOR_UNLOAD, with a WAIT_FOR_LOAD in
it. From its first step to its unload its robot takes no other box (US1). Segment S1 waits on S2 when a step of
S2 must finish before S1's unload but not before S1's first step: S2 then has to move, by another robot, while
S1's robot holds its box. The dispatcher starts trips in its order (the validator's), so a wait counts only when
S1 can start before S2, or when S2 waits on S1 too (a cycle: an exchange, X to Y's spot and Y to X's; a free spot
in between breaks it). S and every segment it reaches through such waits may be held at once: they need as many
different robots in service, each one able to run its segment.

Two exchanges that may run at the same time are counted together (H01, 2026-12-16: two swaps, two carriers, and each
carrier took a box of a different swap and waited for the other for ever).
"""

from __future__ import annotations

from itertools import combinations

from stores.agents.cargo_segments import Segment, counted, reach, segments, waits

FREE_SPOT = "a free spot in between"  # compact/exchange.py says where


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
        need = f"{len(cycle)} robots that can carry them at once"
        return f"{what} needs {need}, or {FREE_SPOT}; {now}."
    held, other = label(segs[start].box), label(segs[min(edges[start])].box)
    return (
        f"The robot that picks {held} would hold it while waiting for {other} to be moved; {now}: "
        f"make {held}'s pick wait until {other} is put down."
    )


def _starts_after(segs: list[Segment], late: set[int], early: set[int], ancestors, settled) -> bool:
    """Has every trip of ``early`` its robot before any trip of ``late`` starts?"""
    return all(
        segs[i].keys[0] in settled or segs[i].keys[0] in ancestors[segs[j].keys[0]]
        for i in early
        for j in late
    )


def _at_once_reason(segs: list[Segment], one: set[int], two: set[int]) -> str:
    first, then = (" and ".join(label(segs[i].box) for i in sorted(group)) for group in (one, two))
    robots = ", ".join(sorted(set().union(*(segs[i].robots for i in one | two))))
    return (
        f"Two exchanges at the same time, {first} and {then}: each robot could hold a box of a different one and "
        f"wait for ever (only {robots} can carry them). Do one after the other: make the picks of {then} wait "
        f"until {first} are put down."
    )


def holding_errors(groups, ordered, ancestors, eligible, active, settled) -> list[str]:
    """groups: affinity group -> steps in order; ordered: the validator's step order."""
    segs = segments(groups, eligible, active, settled)
    edges = counted(segs, waits(segs, ancestors), {key: n for n, key in enumerate(ordered)})
    errors, seen, fine = [], set(), []
    for start in range(len(segs)):
        group = reach(start, edges)
        key = frozenset(group)
        if len(group) < 2 or key in seen or any(not segs[i].robots for i in group):
            continue
        seen.add(key)
        if _matched(segs, group):
            fine.append(group)
        else:
            errors.append(_reason(segs, start, group, edges))
    for one, two in combinations(fine, 2):
        if one & two or _starts_after(segs, one, two, ancestors, settled):
            continue
        if not _starts_after(segs, two, one, ancestors, settled) and not _matched(segs, one | two):
            errors.append(_at_once_reason(segs, one, two))
    return errors
