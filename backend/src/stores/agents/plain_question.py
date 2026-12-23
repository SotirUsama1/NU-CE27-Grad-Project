"""Part E: a question to a person in names a person knows. The map's own names ("cross_D_v-7_n160", in Gazebo's
first question, 2026-12-24) are turned into places before the LLM writes, and once more in what it wrote."""

from __future__ import annotations

import math
import re

NEAR_M = 6.0  # a corridor point this close to a dock or the start is said to be near it
NAME = re.compile(r"(?:\bbox )?(?<![\w-])[a-z]+_[\w-]*\w")


def plain_names(topo, text: str) -> str:
    nodes = topo.ensure_loaded().nodes

    def plain(match: re.Match) -> str:
        name = match[0].removeprefix("box ")
        node = nodes.get(name)
        if node is None:
            return match[0]
        if node["type"] in ("aisle", "junction"):
            return _corridor(nodes, node)
        return f"zone {node['zone']}" if node["type"] == "zone" else node.get("label") or name

    return NAME.sub(plain, text)


def _corridor(nodes: dict, node: dict) -> str:
    def far(other: dict) -> float:
        return math.hypot(other["x"] - node["x"], other["y"] - node["y"])

    near = min((n for n in nodes.values() if n["type"] in ("dock", "home")), key=far)
    words = "the corridor" + (f" in zone {node['zone']}" if node.get("zone", "?") != "?" else "")
    return words + (f" near the {near['label']}" if far(near) <= NEAR_M else "")


def next_question(topo, question: dict, place: str, text: str | None) -> str:
    """What to ask after an unclear answer: the LLM's ``text``, or a plain yes/no question when it wrote none or does
    not name the new ``place`` (a yes to it must be a yes to that place)."""
    shelf = place.startswith("box_")
    named, text = plain_names(topo, place), plain_names(topo, (text or "").strip())
    if text and (
        place == question["place"] or named in text and (not shelf or "shelf" in text.lower())
    ):
        return text
    where = f"the shelf spot of {named}" if shelf else named
    if place == question["box"]:
        where = "its own shelf spot"
    box = plain_names(topo, question["box"])
    return f"May {question['robot']} put {box} at {where}? Please answer yes or no."
