"""M0+ (C6 US5 AC1): a rule planner written against the dev texts of S1-S9, answering in the compact format."""

from __future__ import annotations

from benchmarks.rules.items import deliveries, sentences
from benchmarks.rules.message import Brief
from benchmarks.rules.words import COLLECT_NOW, GATE, INSPECTION, LABEL, SWAP, box_id, destinations


def inspected(sentence: str, match_end: int) -> str | None:
    """What a scout checks: a box named after the verb, else the place word after it ("it": the one before)."""
    rest = sentence[match_end:]
    if label := LABEL.search(rest):
        return box_id(label[1], label[2])
    places = destinations(sentence)
    after = [place for at, place in places if at >= match_end]
    before = [place for at, place in places if at < match_end]
    if after and not rest.lstrip().lower().startswith("it"):
        return after[0]
    return before[-1] if before else (after[0] if after else None)


def swap_steps(brief: Brief) -> list[dict] | None:
    boxes = list(dict.fromkeys(box_id(*label) for label in LABEL.findall(brief.text)))
    if not SWAP.search(brief.text) or len(boxes) != 2 or not all(map(brief.carriable, boxes)):
        return None
    a, b = boxes
    return [
        {"id": "a_pick", "do": "PICK", "box": a},
        {"id": "b_pick", "do": "PICK", "box": b},
        {"id": "a_put", "do": "PLACE", "box": a, "at": f"slot:{b}", "after": ["b_pick"]},
        {"id": "b_put", "do": "PLACE", "box": b, "at": f"slot:{a}", "after": ["a_pick"]},
    ]


def plan(brief: Brief) -> dict:
    if steps := swap_steps(brief):
        return {"summary": "M0+ swap", "infeasible_reason": None, "steps": steps}
    moves, by_sentence, unmovable = deliveries(brief)
    checks: list[dict] = []
    gates: dict[tuple[str, str], str] = {}  # (box, "pick" | "put") -> check id
    for sentence in sentences(brief.text):
        for match in INSPECTION.finditer(sentence):
            target = inspected(sentence, match.end())
            if target and all(check["at"] != target for check in checks):
                checks.append({"id": f"check_{len(checks) + 1}", "do": "INSPECT", "at": target})
        if not (checks and GATE.search(sentence)):
            continue
        target = checks[-1]["at"]
        own = by_sentence.get(sentence, [])
        named = [box_id(*label) for label in LABEL.findall(sentence) if box_id(*label) in moves]
        to_target = [box for box, place in moves.items() if place == target]
        gated = [b for b in own if moves[b] == target] or own or named or to_target or list(moves)
        kind = "put" if COLLECT_NOW.search(sentence) else "pick"
        for box in gated:
            gates[(box, kind)] = checks[-1]["id"]
    if not moves and not checks:
        reason = (
            f"no robot can carry {', '.join(unmovable)}"
            if unmovable
            else "no box and place M0+ knows"
        )
        return {"summary": "M0+ found nothing to do", "infeasible_reason": reason, "steps": []}
    first = {}  # one check per real place: "truck" and "dock" may be the same place (aliases)
    for check in checks:
        first.setdefault(brief.place(check["at"]), check["id"])
    same = {check["id"]: first[brief.place(check["at"])] for check in checks}
    steps = [{"id": name, "do": "INSPECT", "at": place} for place, name in first.items()]
    rejected = [
        {"item": box, "reason": "no robot can carry it"} for box in dict.fromkeys(unmovable)
    ]
    for box, place in moves.items():
        for kind, extra in (("pick", {}), ("put", {"at": brief.place(place)})):
            step: dict = {
                "id": f"{box}_{kind}",
                "do": "PICK" if kind == "pick" else "PLACE",
                "box": box,
                **extra,
            }
            if (box, kind) in gates:
                step["after"] = [same[gates[(box, kind)]]]
            steps.append(step)
    return {
        "summary": f"M0+ {len(moves)} deliveries, {len(checks)} checks",
        "infeasible_reason": None,
        "rejected": rejected,
        "steps": steps,
    }
