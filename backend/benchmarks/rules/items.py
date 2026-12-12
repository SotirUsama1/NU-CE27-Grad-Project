"""M0+: which boxes go where. One delivery per box; "X or Y" and "a box on level N of rack R" become the first
candidate a robot can carry; a box no robot can carry is left out and named."""

from __future__ import annotations

import re

from benchmarks.rules.message import Brief
from benchmarks.rules.words import (
    CHOICE,
    INSPECTION,
    LABEL,
    TO_PLACE,
    box_id,
    destinations,
    rack_level,
)


def sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"[.;!?؟\n]+\s*", text) if part.strip()]


def is_check_only(sentence: str) -> bool:
    """A sentence about checking or waiting that sends nothing anywhere."""
    waits_for_check = "wait" in sentence.lower() and re.search(
        r"check|inspect", sentence, re.IGNORECASE
    )
    return bool(INSPECTION.search(sentence) or waits_for_check) and not TO_PLACE.search(sentence)


def items_in(sentence: str, brief: Brief) -> list[tuple[int, list[str]]]:
    """(position, candidate boxes) of each box the sentence names or describes."""
    found, taken = [], []
    for match in CHOICE.finditer(sentence):
        found.append((match.start(), [box_id(*label) for label in LABEL.findall(match[0])]))
        taken.append(match.span())
    for match in LABEL.finditer(sentence):
        if not any(start <= match.start() < end for start, end in taken):
            found.append((match.start(), [box_id(match[1], match[2])]))
    if described := rack_level(sentence):
        rack, level = described
        boxes = sorted(
            b
            for b, f in brief.facts.items()
            if f.get("rack") == rack and f.get("shelf_level") == level
        )
        found.append((sentence.lower().find("level"), boxes))
    return sorted(found)


def destination_of(position: int, sentence: str, whole: str) -> str | None:
    """The first place word after the box, else the last one before it, else the text's only place."""
    places = destinations(sentence)
    after = [place for at, place in places if at > position]
    before = [place for at, place in places if at < position]
    if after or before:
        return after[0] if after else before[-1]
    named = {place for _, place in destinations(whole)}
    return named.pop() if len(named) == 1 else None


def deliveries(brief: Brief) -> tuple[dict[str, str], dict[str, list[str]], list[str]]:
    """{box: place}, {sentence: its boxes}, and the named boxes no robot can carry."""
    moves: dict[str, str] = {}
    by_sentence: dict[str, list[str]] = {}
    unmovable: list[str] = []
    for sentence in sentences(brief.text):
        if is_check_only(sentence):
            continue
        for position, candidates in items_in(sentence, brief):
            box = next((b for b in candidates if brief.carriable(b)), None)
            place = destination_of(position, sentence, brief.text)
            if box is None:
                unmovable += [b for b in candidates if b in brief.facts and len(candidates) == 1]
            elif place and box not in moves:
                moves[box] = place
                by_sentence.setdefault(sentence, []).append(box)
    return moves, by_sentence, unmovable
