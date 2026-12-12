"""The words M0+ knows: places, box names, rack levels, waiting and checking (written against the dev texts)."""

from __future__ import annotations

import re

DESTINATIONS = (  # place words; a word that is another place's alias (the truck: the dock) is mapped at the end
    (re.compile(r"\btruck\b|الشاحنة|التراك|العربية", re.IGNORECASE), "truck"),
    (re.compile(r"\bdock\b|\bconveyor\b|الدوك|السير", re.IGNORECASE), "dock"),
    (re.compile(r"\bhome\b", re.IGNORECASE), "home"),
)
ZONE = re.compile(r"\bzone\s+([a-d])\b", re.IGNORECASE)
LABEL = re.compile(r"\b([A-Da-d])[-_ ]?(\d{3})\b")
CHOICE = re.compile(
    r"(?:\b[A-Da-d][-_ ]?\d{3}\b\s*,?\s*(?:\bor\b|/|أو|او)\s*)+\b[A-Da-d][-_ ]?\d{3}\b",
    re.IGNORECASE,
)
RACK = r"rack\s+([A-Da-d]\d)[-_ ]?(\d)"
LEVEL_OF_RACK = re.compile(r"level\s+(\d)\s+of\s+" + RACK, re.IGNORECASE)
RACK_LEVEL = re.compile(RACK + r",?\s+(?:shelf\s+)?level\s+(\d)", re.IGNORECASE)
SWAP = re.compile(r"\bswap\b|\bexchange\b|where\s+\S+\s+is\b|بدّل|بدل|تبديل", re.IGNORECASE)
INSPECTION = re.compile(
    r"\bscouts?\b|\binspect(?:s|ed)?\b|\bcheck(?:s|ed)?\s+(?:the|box|zone)\b", re.IGNORECASE
)
GATE = re.compile(
    r"\bwait|only after|only once|\bfirst\b|after (?:that|the|this|a)\b[^.]*\bcheck", re.IGNORECASE
)
COLLECT_NOW = re.compile(
    r"(?:collect|pick)\w*\s+(?:it\s+)?(?:up\s+)?(?:now|immediately|right away)|loaded|carried to",
    re.IGNORECASE,
)
TO_PLACE = re.compile(
    r"\bto\s+(?:the\s+)?(?:\w+\s+){0,3}(?:truck|dock|conveyor|zone|home)\b|->|→|على", re.IGNORECASE
)


def box_id(letter: str, number: str) -> str:
    return f"box_{letter.lower()}_{number}"


def destinations(text: str) -> list[tuple[int, str]]:
    """(position, place id) of each place word, in order."""
    found = [(m.start(), place) for pattern, place in DESTINATIONS for m in pattern.finditer(text)]
    found += [(m.start(), f"zone_{m[1].lower()}") for m in ZONE.finditer(text)]
    return sorted(found)


def rack_level(text: str) -> tuple[str, int] | None:
    """('rack_d1_0', 2) for "level 2 of rack D1-0" or "rack D1-0, level 2"."""
    if m := LEVEL_OF_RACK.search(text):
        return f"rack_{m[2].lower()}_{m[3]}", int(m[1])
    if m := RACK_LEVEL.search(text):
        return f"rack_{m[1].lower()}_{m[2]}", int(m[3])
    return None
