"""Another box in place of one whose pick failed, when the mission's text offers it ("A-032 or A-042, only one";
hard-40 H27 in Gazebo, 2026-12-16: the planner chose A-042, the code refused it twice, A-032 failed twice more).
Offered: named with only "or" and commas between it and the failed box, or after a word of condition in the sentence
("if A-111 cannot be carried, A-042"). A box the mission already handles is no replacement.
"""

from __future__ import annotations

import re

from helpers.asked import own_words
from helpers.box_catalog import _NAMED_BOX, box_catalog, find_box
from stores.agents.compact.schema import CompactPlan
from stores.agents.text_fallback import CHOICE, SENTENCE

LOAD, UNLOAD = "WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD"
_OR = re.compile(r"(?:\s|,|،|\bor\b|\bbox\b|(?<!\w)(?:أو|او)(?!\w))*", re.IGNORECASE)


def failed_box(tasks: list[dict], failure: dict) -> str | None:
    """The box of the failed step while no robot holds it yet, else None."""
    failed = next((row for row in tasks if row["id"] == failure.get("task_id")), {})
    box = (failed.get("affinity_group") or "").removeprefix("cargo_")
    rows = [row for row in tasks if row["affinity_group"] == failed.get("affinity_group")]
    held = any(row["primitive_type"] == LOAD and row["status"] == "COMPLETED" for row in rows)
    return box if box in box_catalog() and not held else None


def offered(text: str, failed: str) -> set[str]:
    """The boxes the text offers in place of this one."""
    found: set[str] = set()
    for sentence in SENTENCE.split(own_words(text)):
        names = [(m, find_box(f"{m[1]}-{m[2]}")) for m in _NAMED_BOX.finditer(sentence)]
        boxes = [(m, box[0]) for m, box in names if box]
        if failed not in {box for _, box in boxes}:
            continue
        chain: list[str] = []
        chosen, end = False, 0  # chosen: a word "or" stands in the chain
        for match, box in boxes:
            between = sentence[end : match.start()]
            if chain and not _OR.fullmatch(between):
                found |= set(chain) if chosen and failed in chain else set()
                chain, chosen = [], False
            chosen = chosen or bool(chain and CHOICE.search(between))
            chain.append(box)
            end = match.end()
        found |= set(chain) if chosen and failed in chain else set()
        if word := CHOICE.search(sentence):
            found |= {box for match, box in boxes if match.start() > word.end()}
    return found - {failed}


def without_rejection(plan: CompactPlan, box: str | None) -> CompactPlan:
    """A REPLAN may say that the box it gives up is rejected: here the pick failed, so it is no fleet fact."""
    return plan.model_copy(update={"rejected": [r for r in plan.rejected if r.item != box]})


def not_replaced(text: str, tasks: list[dict], failure: dict, removed: list, added: list) -> list:
    """The removed steps that still need the same cargo: all, or without those of a failed box that exactly one
    offered box replaces, put down where the failed one was to go."""
    box = failed_box(tasks, failure)
    group = f"cargo_{box}"
    if box is None or any(step["affinity_group"] == group for step in added):
        return removed
    known = {(row.get("params") or {}).get("item") for row in tasks}
    loads = {s["params"].get("item") for s in added if s["primitive_type"] == LOAD}
    new = loads & (offered(text, box) - known)
    ends = [
        r["target_node"]
        for r in removed
        if (r["primitive_type"], r["affinity_group"]) == (UNLOAD, group)
    ]
    puts = [
        s["target_node"]
        for s in added
        if s["primitive_type"] == UNLOAD and s["params"].get("item") in new
    ]
    if len(new) != 1 or ends != puts:
        return removed
    return [row for row in removed if row["affinity_group"] != group]
