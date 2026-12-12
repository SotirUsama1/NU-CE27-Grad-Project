"""C6 S6: in an exchange each box goes onto the other box's spot, and only after that box has been picked."""

from __future__ import annotations

from benchmarks.planning import LOAD, UNLOAD, Dag


def evaluate_exchange(steps: list[dict] | None, pairs: tuple[tuple[str, str], ...]) -> dict:
    """pairs: (box, spot), the spot being the node of the box that stood there. Every unload of box at spot must
    come after a load of the box on that spot."""
    dag = Dag(steps or [])
    if dag.error:
        return {"ok": False, "violations": [dag.error]}
    violations = []
    for box, spot in pairs:
        puts = [
            s
            for s in dag.steps
            if s.get("primitive_type") == UNLOAD
            and s.get("target_node") == spot
            and dag.box_of(s) == box
        ]
        takes = [s for s in dag.steps if s.get("primitive_type") == LOAD and dag.box_of(s) == spot]
        if not puts:
            violations.append(f"{box} is never put on the spot of {spot}")
        elif not all(any(dag.before(take, put) for take in takes) for put in puts):
            violations.append(f"{box} is put on the spot of {spot} before {spot} is picked up")
    return {"ok": not violations, "violations": violations}
