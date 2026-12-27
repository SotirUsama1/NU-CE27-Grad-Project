"""Messages of the "compact" planner prompt: a fixed system message, then everything that changes."""

from __future__ import annotations

import json

from helpers.asked import times_asked
from helpers.live_state import LiveState, replay
from stores.agents.compact.carriers import with_carriers
from stores.agents.prompts.cards import capability_cards
from stores.agents.prompts.compact_template import (
    COMPACT_CONTEXT,
    COMPACT_RETRY,
    COMPACT_SYSTEM,
    MOVABLE_FACTS,
    NAMED_FACTS,
)
from stores.agents.prompts.live import render_live
from stores.agents.prompts.locations import render_location_summary
from stores.agents.prompts.mission_chat import PLAN_FROM_CHAT
from stores.agents.prompts.retry import unique_errors


def compact_system() -> str:
    """The fixed system message: rules and examples, then the robots' capability cards (US9 AC1)."""
    return f"{COMPACT_SYSTEM}\n\n{capability_cards()}"


def build_compact_messages(
    text: str,
    location_summary: dict[str, dict],
    fleet_state: list[dict] | None,
    blocked_nodes: list[str] | None,
    validation_feedback: list[str] | None,
    box_facts: list[dict] | None,
    previous_candidate: object,
    live: LiveState | None = None,
    robot_work: list[dict] | None = None,
) -> list[tuple[str, str]]:
    """``live`` and ``robot_work`` (world_state.get_live_state / get_robot_work) default to the untouched
    catalog and no robot at work."""
    now = render_live(
        text, fleet_state, live or replay([]), robot_work or [], box_facts, blocked_nodes
    )
    user = COMPACT_CONTEXT.format(
        location_index=render_location_summary(location_summary),
        facts_title=MOVABLE_FACTS if any("zone" in f for f in box_facts or []) else NAMED_FACTS,
        box_facts="\n".join(
            json.dumps(with_carriers(fact), sort_keys=True) for fact in box_facts or []
        )
        or "(none)",
        live=now,
        text=text,
    )
    if times_asked(text):  # only in a chat: every other mission gets the prompt it always had
        user += PLAN_FROM_CHAT
    if validation_feedback:
        user += COMPACT_RETRY.format(
            previous=json.dumps(previous_candidate, sort_keys=True),
            errors="\n".join(f"- {error}" for error in unique_errors(validation_feedback)),
        )
    return [("system", compact_system()), ("user", user)]
