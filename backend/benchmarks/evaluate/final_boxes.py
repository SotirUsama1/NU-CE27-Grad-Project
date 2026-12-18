"""The verdict of a hard mission (docs/plans/hard-40.md), from its finished task rows alone: every box where it
belongs, in the asked order, and no other box touched; or rejected, with the right reason and nothing moved."""

from __future__ import annotations

from benchmarks.expectations.hard40 import Answer


def moves(rows: list[dict]) -> tuple[dict[str, dict], dict[str, dict]]:
    """(box -> its first finished load, box -> its last finished unload)."""
    done = sorted(
        (r for r in rows if r["status"] == "COMPLETED" and r["item"] and r["completed_at"]),
        key=lambda r: r["completed_at"],
    )
    picked: dict[str, dict] = {}
    put: dict[str, dict] = {}
    for row in done:
        if row["primitive_type"] == "WAIT_FOR_LOAD":
            picked.setdefault(row["item"], row)
        elif row["primitive_type"] == "WAIT_FOR_UNLOAD":
            put[row["item"]] = row
    return picked, put


def judge(answer: Answer, status: str, rows: list[dict], reason: str | None) -> list[str]:
    """What is wrong with the run; empty when it is right."""
    picked, put = moves(rows)
    if answer.reject:
        errors = [] if status == "REJECTED" else [f"should be rejected, ended {status}"]
        errors += [f"{box} was picked up" for box in picked]
        said = (reason or "").casefold()
        if not errors and not any(term.casefold() in said for term in answer.reject):
            errors.append(f"rejected for another reason: {reason or 'none given'}")
        return errors
    errors = [] if status in answer.ends else [f"ended {status}"]
    at = {box: row["target_node"] for box, row in put.items()}
    errors += [
        f"{box} is at {at.get(box, 'its own spot')}, not {node}"
        for box, node in answer.final
        if at.get(box) != node
    ]
    for count, boxes, node in answer.pools:
        found = sum(at.get(box) == node for box in boxes)
        if found != count:
            errors.append(f"{found} boxes at {node}, not {count}")
    errors += [
        f"{box} is not on its robot" for box in answer.held if box not in picked or box in put
    ]
    allowed = {box for box, _ in answer.final} | set(answer.held)
    for _, boxes, node in answer.pools:
        allowed |= {box for box in boxes if at.get(box) == node}
    errors += [f"{box} should not move" for box in picked if box not in allowed]
    for first, second in answer.order:
        both = first in put and second in put
        if both and put[first]["completed_at"] >= put[second]["completed_at"]:
            errors.append(f"{second} arrived before {first}")
    for first, second in answer.pick_after:
        both = first in put and second in picked
        if both and picked[second]["claimed_at"] < put[first]["completed_at"]:
            errors.append(f"{second} was picked before {first} was put down")
    return errors
