"""What M0+ reads from the planner's messages: the same user message the LLM gets (C6 US5 AC1, D8)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

PLACE_ID = re.compile(r"\(([^()]*;\s*)?id:\s*([\w-]+)\)")
FREE_SPOT = re.compile(r"^- slot:(\S+)", re.MULTILINE)
ALIAS = re.compile(r"also called ([^,(]+?)(?=,| \()")


@dataclass
class Brief:
    text: str
    facts: dict[str, dict] = field(default_factory=dict)  # box id -> fact
    places: set[str] = field(default_factory=set)
    free_spots: list[str] = field(default_factory=list)
    aliases: dict[str, str] = field(
        default_factory=dict
    )  # "truck" -> "dock" from "also called" in the places

    def place(self, word: str) -> str:
        return self.aliases.get(word, word)

    def carriable(self, box: str) -> bool:
        return bool(self.facts.get(box, {}).get("robots_that_can_carry"))


def read_brief(messages) -> Brief:
    """The mission, the box facts, the place ids and the free spots of the last user message."""
    user = messages[-1]
    content = user[1] if isinstance(user, (tuple, list)) else getattr(user, "content", user)
    text = content.rsplit("Mission:", 1)[-1].strip()
    brief = Brief(text, places={match[1] for match in PLACE_ID.findall(content)})
    for line in content.splitlines():
        if line.startswith("{"):
            fact = json.loads(line)
            brief.facts[fact.get("id") or fact.get("label")] = fact
    brief.free_spots = FREE_SPOT.findall(content.split("Now:", 1)[-1])
    for line in content.splitlines():
        if (ids := PLACE_ID.findall(line)) and (names := ALIAS.findall(line)):
            brief.aliases |= {name.strip().split()[-1].lower(): ids[-1][1] for name in names}
    return brief
