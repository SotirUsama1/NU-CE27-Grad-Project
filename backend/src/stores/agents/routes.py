"""Edge routing of the agent workflow (split out of graph.py): which node runs next."""

from __future__ import annotations

import logging

from langgraph.graph import END, START, StateGraph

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
    if decision == Decision.ASK_PERSON:
        return END  # the failure stays open until the person answers (person_answer.py)
    logger.warning("Supervisory decision %s ends the workflow (ESCALATE)", decision)
    return END


def wire_edges(workflow: StateGraph, validated: bool) -> None:
    """The workflow's edges; ``validated``: the interpretation goes through the validator node (an LLM)."""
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

    if not validated:
        workflow.add_conditional_edges(
            INTERPRETATION, route_after_interpretation, {EXECUTION: EXECUTION, END: END}
        )
    else:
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
