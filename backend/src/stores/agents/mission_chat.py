"""What the person reads when a mission is not clear: a normal chat reply of the same model, instead of the planner's
one-line question (the user's choice, 2026-12-26). The planner still decides alone whether a mission is clear, with
its own prompt; this second call only happens when it is not, so a clear mission is planned as before."""

from __future__ import annotations

import logging

from helpers.asked import turns
from helpers.config import get_settings
from helpers.movable_boxes import movable_box_facts
from helpers.rack_lookup import mission_box_facts
from stores.agents.compact.carriers import with_carriers
from stores.agents.prompts.locations import render_location_summary
from stores.agents.prompts.mission_chat import CHAT_SYSTEM, CLAUDE, END
from stores.topo.TopoGraphStore import extract_relevant_location_summary

logger = logging.getLogger(__name__)
ROLE = {"person": "user", "llm": "assistant"}


def box_lines(text: str) -> str:
    """The boxes the talk names, then every box that can be moved."""
    lines: dict[str, None] = {}
    for fact in map(with_carriers, mission_box_facts(text) + movable_box_facts()):
        robots = ", ".join(fact.get("robots_that_can_carry") or []) or "no robot"
        where = f"zone {fact['label'][0]}, level {fact.get('shelf_level')}"
        lines[f"{fact['label']}, {where}, {fact.get('mass_kg')} kg, {robots}"] = None
    return "\n".join(lines) or "(none)"


def place_lines(topo, text: str) -> str:
    """Where a box can go; a rack or a corridor point is not a place for one."""
    summary = extract_relevant_location_summary(topo, text, 0)
    places = {}
    for zone, data in summary.items():
        marks = [mark for mark in data.get("landmarks") or [] if mark.get("kind") != "rack"]
        if marks:
            places[zone] = {"landmarks": marks}
    return render_location_summary(places)


def chat_messages(topo, text: str, open_point: str) -> list[tuple[str, str]]:
    system = CHAT_SYSTEM.format(
        who=CLAUDE if get_settings().LLM_PROVIDER == "bedrock" else "",
        open_point=open_point,
        end=END,
        boxes=box_lines(text),
        places=place_lines(topo, text),
    )
    return [("system", system), *((ROLE[turn["who"]], turn["text"]) for turn in turns(text))]


async def chat_reply(llm, topo, text: str, open_point: str) -> tuple[str, bool] | None:
    """The reply, and whether the person dropped the mission; None when the model gives no reply."""
    if get_settings().OPENAI_JSON_MODE:  # that server writes only JSON
        return None
    try:
        reply = (await llm.ainvoke(chat_messages(topo, text, open_point))).content.strip()
    except Exception as exc:  # noqa: BLE001
        logger.warning("No chat reply (%s); the planner's own words are used", type(exc).__name__)
        return None
    words = reply.replace(END, "").strip()
    return (words, reply.endswith(END)) if words else None
