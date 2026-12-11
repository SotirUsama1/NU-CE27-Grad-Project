"""Build the planner's messages: system prompt, facts, mission, and any validation errors."""

from __future__ import annotations

import json

from helpers.live_state import LiveState
from stores.agents.prompts.c5_easy import C5_EASY_EXAMPLES, C5_EASY_GUIDANCE
from stores.agents.prompts.compact import build_compact_messages
from stores.agents.prompts.dag_examples import DAG_EXAMPLES
from stores.agents.prompts.locations import render_location_summary
from stores.agents.prompts.planner_template import (
    BOX_FACTS_TEMPLATE,
    INTERPRETATION_SYSTEM_TEMPLATE,
)
from stores.agents.prompts.retry import compact_candidate, unique_errors

PLANNER_PROMPT_VARIANTS = ("default", "c5_easy", "compact")


def build_interpretation_messages(
    text: str,
    location_summary: dict[str, dict],
    fleet_state: list[dict] | None = None,
    quarantined_nodes: list[str] | None = None,
    validation_feedback: list[str] | None = None,
    box_facts: list[dict] | None = None,
    variant: str = "default",
    previous_candidate: object = None,
    live: LiveState | None = None,
    robot_work: list[dict] | None = None,
) -> list[tuple[str, str]]:
    """Render the grounded fleet planner prompt and any exact validation errors.

    ``box_facts`` (helpers.box_catalog.mentioned_box_facts) adds one section with the catalog facts of the boxes
    the mission names; None leaves the prompt exactly as without it. ``variant`` "c5_easy" (benchmark only) swaps
    the worked examples for easy-box ones, adds the unit, affinity-group and waiting guidance, and on a retry shows
    the previous candidate compactly with the deduplicated errors; "compact" (prompts.compact) asks for PICK/PLACE/
    INSPECT commands under a fixed system message; "default" is the production prompt."""
    if variant not in PLANNER_PROMPT_VARIANTS:
        raise ValueError(f"unknown planner prompt variant {variant!r}")
    if variant == "compact":
        return build_compact_messages(
            text,
            location_summary,
            fleet_state,
            quarantined_nodes,
            validation_feedback,
            box_facts,
            previous_candidate,
            live,
            robot_work,
        )
    easy = variant == "c5_easy"
    system = INTERPRETATION_SYSTEM_TEMPLATE.format(
        examples=C5_EASY_EXAMPLES if easy else DAG_EXAMPLES,
        location_index=render_location_summary(location_summary),
        fleet_state=json.dumps(fleet_state or [], sort_keys=True),
        quarantined_nodes=json.dumps(quarantined_nodes or []),
    )
    if easy:
        system += C5_EASY_GUIDANCE
    if box_facts is not None:
        system += BOX_FACTS_TEMPLATE.format(
            box_facts="\n".join(json.dumps(fact, sort_keys=True) for fact in box_facts) or "(none)"
        )
    user = f"Mission: {text}"
    if easy and validation_feedback:
        user += "\n\nYour previous candidate was rejected. It was:\n" + compact_candidate(
            previous_candidate
        )
        user += "\n\nFix every one of these validation errors and answer with the complete corrected plan:\n"
        user += "\n".join(f"- {error}" for error in unique_errors(validation_feedback))
    elif validation_feedback:
        user += "\n\nCorrect the previous plan using these validation errors:\n"
        user += "\n".join(f"- {error}" for error in validation_feedback)
    return [("system", system), ("user", user)]
