"""LangGraph workflow wiring for the CyberScape agent worker (Phase 6).

One ``StateGraph`` handles both entry paths:

* a NEW MISSION (``text`` present) -> ``interpretation`` (DAG or regex intent)
  -> ``validator`` (DAG mode only)
  -> ``execution`` (persist primitives, wake the dispatcher)
* a FAILURE (``failure_context`` present, a Nav2 STATUS_ABORTED event)
  -> ``supervisory`` (triage) -> REPLAN to ``execution``, RETRY to
  ``retry``, ESCALATE to ``END``.

Nodes are plain closures built in the other agent modules.
"""

from __future__ import annotations

import logging
from typing import Any

from langgraph.graph import END, START, StateGraph

from helpers.config import get_settings
from stores.agents.execution import make_execution_node
from stores.agents.interpretation import make_interpretation_node
from stores.agents.state import (
    DECISION,
    EXECUTION,
    INTERPRETATION,
    RETRY,
    SUPERVISORY,
    VALIDATOR,
    Decision,
    WorkflowState,
)
from stores.agents.supervisory import (
    make_retry_node,
    make_supervisory_node,
)
from stores.agents.validator import make_validator_node
from stores.topo.TopoGraphStore import TopoGraphStore

logger = logging.getLogger(__name__)


def route_entry(state: WorkflowState) -> str:
    """Route failure events, persisted interpretations and new submissions."""
    if state.get("failure_context"):
        return SUPERVISORY
    if state.get("intent") or state.get("dag_plan"):
        return EXECUTION
    return INTERPRETATION


def route_after_interpretation(state: WorkflowState) -> str:
    return EXECUTION if state.get("intent") else END


def route_after_validation(state: WorkflowState) -> str:
    if state.get("dag_plan"):
        return EXECUTION
    return INTERPRETATION if state.get("retry_validation") else END


def route_after_supervisory(state: WorkflowState) -> str:
    """Supervisory triage outcome -> REPLAN/RETRY/ESCALATE edges."""
    decision = state.get(DECISION) or Decision.ESCALATE
    if decision in (Decision.REPLAN, Decision.PATCH_DAG):
        return EXECUTION
    if decision == Decision.RETRY:
        return RETRY
    if decision == Decision.CANCELED:
        logger.info("Supervisory decision CANCELED ends the workflow gracefully (END)")
        return END
    logger.warning("Supervisory decision %s ends the workflow (ESCALATE)", decision)
    return END


def build_llm():
    """Build the chat model for interpretation/triage, or ``None``.

    Returns a ``langchain-openai`` ``ChatOpenAI`` only when an API key is
    configured; an empty key (CI default) or a missing langchain-openai
    install keeps the whole workflow deterministic (regex parsing +
    heuristic triage).
    """
    settings = get_settings()
    if not settings.OPENAI_API_KEY:
        return None
    try:
        from langchain_openai import ChatOpenAI
    except ImportError:  # pragma: no cover - depends on the local install
        logger.warning("OPENAI_API_KEY set but langchain-openai is not installed")
        return None
    kwargs: dict[str, Any] = {
        "model": settings.OPENAI_MODEL,
        "temperature": 0,
        "api_key": settings.OPENAI_API_KEY,
    }
    if settings.OPENAI_BASE_URL:
        kwargs["base_url"] = settings.OPENAI_BASE_URL
    return ChatOpenAI(**kwargs)


def build_graph(
    db=None,
    topo: TopoGraphStore | None = None,
    llm=None,
    redis_client=None,
    max_boxes_per_zone: int | None = None,
    max_retries: int | None = None,
    enable_closed_loop_patch: bool = True,
    validator_max_retries: int | None = None,
    targeted_retrieval: bool = True,
    box_facts: bool = True,
    planner_prompt: str = "default",
):
    """Compile the CyberScape agent workflow graph.

    Args:
        db: ``models.Database`` (or compatible) for persistence.
        topo: ``TopoGraphStore`` grounding the interpreter; defaults to a lazily
            loaded graph from the configured topo file.
        llm: chat model for interpretation and triage (``None`` = rules only).
        redis_client: publishes ``cyberscape:mission:new`` after sequencing.
        max_boxes_per_zone: prompt grounding cap (default from settings).
        max_retries: supervisory attempt budget (default from settings).
        box_facts: give the planner the catalog facts of the boxes named in the mission (benchmark baseline: False).
        planner_prompt: planner prompt variant (prompts.PLANNER_PROMPT_VARIANTS; "c5_easy" is benchmark-only).
    """
    topo = (topo if topo is not None else TopoGraphStore()).ensure_loaded()

    workflow = StateGraph(WorkflowState)

    workflow.add_node(
        INTERPRETATION,
        make_interpretation_node(
            topo,
            db=db,
            llm=llm,
            max_boxes_per_zone=max_boxes_per_zone,
            redis_client=redis_client,
            targeted_retrieval=targeted_retrieval,
            box_facts=box_facts,
            planner_prompt=planner_prompt,
        ),
    )
    workflow.add_node(EXECUTION, make_execution_node(db=db, redis_client=redis_client))
    workflow.add_node(
        SUPERVISORY,
        make_supervisory_node(
            db=db,
            llm=llm if enable_closed_loop_patch else None,
            max_retries=max_retries,
            topo=topo,
            redis_client=redis_client,
            enable_closed_loop_patch=enable_closed_loop_patch,
        ),
    )
    workflow.add_node(RETRY, make_retry_node(db=db))

    # Conditional entry (plan 6.1): failure -> supervisory, else interpretation.
    workflow.add_conditional_edges(
        START,
        route_entry,
        {
            SUPERVISORY: SUPERVISORY,
            INTERPRETATION: INTERPRETATION,
            EXECUTION: EXECUTION,
        },
    )

    if llm is None:
        workflow.add_conditional_edges(
            INTERPRETATION, route_after_interpretation, {EXECUTION: EXECUTION, END: END}
        )
    else:
        workflow.add_node(
            VALIDATOR,
            make_validator_node(
                topo, db=db, redis_client=redis_client, max_retries=validator_max_retries
            ),
        )
        workflow.add_edge(INTERPRETATION, VALIDATOR)
        workflow.add_conditional_edges(
            VALIDATOR,
            route_after_validation,
            {EXECUTION: EXECUTION, INTERPRETATION: INTERPRETATION, END: END},
        )
    workflow.add_edge(EXECUTION, END)

    # supervisory -> [execution | retry | END]
    workflow.add_conditional_edges(
        SUPERVISORY,
        route_after_supervisory,
        {
            EXECUTION: EXECUTION,
            RETRY: RETRY,
            END: END,
        },
    )
    workflow.add_edge(RETRY, END)

    return workflow.compile()
