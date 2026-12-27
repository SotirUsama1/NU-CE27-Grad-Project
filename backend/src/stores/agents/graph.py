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

from langgraph.graph import StateGraph

from stores.agents.ask_unclear import ask_when_unclear
from stores.agents.execution import make_execution_node
from stores.agents.interpretation import make_interpretation_node
from stores.agents.routes import wire_edges
from stores.agents.side_effects import make_retry_node
from stores.agents.state import (
    EXECUTION,
    INTERPRETATION,
    RETRY,
    SUPERVISORY,
    VALIDATOR,
    WorkflowState,
)
from stores.agents.supervisory import make_supervisory_node
from stores.agents.validator import make_validator_node
from stores.topo.TopoGraphStore import TopoGraphStore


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
        topo: ``TopoGraphStore`` grounding the interpreter (default: the configured topo file).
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
    if llm is not None:
        validator = make_validator_node(
            topo, db=db, redis_client=redis_client, max_retries=validator_max_retries
        )
        workflow.add_node(VALIDATOR, ask_when_unclear(validator, db, llm, topo))

    wire_edges(workflow, validated=llm is not None)
    return workflow.compile()
