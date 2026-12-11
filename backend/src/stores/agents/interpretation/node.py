"""Build the interpretation node: the LLM planner when a model is configured, else the rule path."""

from __future__ import annotations

from helpers.config import get_settings
from stores.agents.interpretation.planner_node import make_planner_node
from stores.agents.interpretation.rule_node import make_rule_node
from stores.topo.TopoGraphStore import TopoGraphStore


def make_interpretation_node(
    topo: TopoGraphStore,
    db=None,
    llm=None,
    max_boxes_per_zone: int | None = None,
    redis_client=None,
    targeted_retrieval: bool = True,
    box_facts: bool = True,
    planner_prompt: str = "default",
):
    """Build the LLM planner or the deterministic legacy interpreter.

    ``box_facts``: give the planner the catalog facts of the boxes the mission names (every attempt).
    ``planner_prompt``: a prompts.PLANNER_PROMPT_VARIANTS name; "c5_easy" is the C5 easy-box benchmark variant."""
    box_cap = (
        get_settings().PROMPT_MAX_BOXES_PER_ZONE
        if max_boxes_per_zone is None
        else max_boxes_per_zone
    )

    if llm is not None:
        return make_planner_node(
            topo,
            db,
            llm,
            box_cap,
            redis_client,
            targeted_retrieval,
            box_facts,
            planner_prompt,
        )
    return make_rule_node(topo, db)
