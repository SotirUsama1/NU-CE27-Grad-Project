"""The planner talks with the person when the mission's text is not clear (which box, how many, where), instead of
refusing the mission (the user's choice, 2026-12-25). It answers with "question" and no steps; the person gets a chat
reply (mission_chat.py), the mission waits, no robot moves for it, and what the person says joins the text
(models/mission_questions.py), which is then planned again.

A first text that is clear but impossible is refused, as before; once they talk, that is one more thing to talk about
("A-111 is fixed, another one?"). A robot stuck on its way asks nobody (PERSON_QUESTION_S = 0). Refused too:
ASK_UNCLEAR_MISSIONS off, the person drops the mission, or still not clear after MAX_QUESTIONS replies."""

from __future__ import annotations

import logging

from helpers.asked import times_asked
from helpers.config import get_settings
from stores.agents.mission_chat import chat_reply
from stores.agents.state import WorkflowState

logger = logging.getLogger(__name__)
MAX_QUESTIONS = 30  # a chat has no real limit; this one only stops a talk that goes nowhere
TOO_LONG = "It is still not clear what to move or where, so I stopped here. No box was moved. Please send the mission again."


def open_point(state: WorkflowState) -> str | None:
    """What a readable answer of the planner leaves open, None when there is nothing or it may not be asked."""
    if state.get("planning_error") or not get_settings().ASK_UNCLEAR_MISSIONS:
        return None
    question = (state.get("compact_candidate") or {}).get("question")
    if question or not times_asked(state.get("text") or ""):
        return question
    return (state.get("dag_candidate") or {}).get("infeasible_reason")


def refused(state: WorkflowState, reason: str) -> dict:
    plan = {**(state.get("dag_candidate") or {}), "infeasible_reason": reason, "steps": []}
    return {**state, "dag_candidate": plan}


def ask_when_unclear(validate, db, llm, topo):
    """The validator node, with the person asked before a plan without steps is refused."""

    async def node(state: WorkflowState) -> dict:
        why, mission_id, text = open_point(state), state.get("mission_id"), state.get("text") or ""
        if not why or db is None or not mission_id:
            return await validate(state)
        if times_asked(text) >= MAX_QUESTIONS:
            return await validate(refused(state, TOO_LONG))
        asked = (state.get("compact_candidate") or {}).get("question")
        # no chat reply: the planner's own question, or its refusal, as before there was a chat
        reply, over = await chat_reply(llm, topo, text, why) or (why, not asked)
        if over:
            return await validate(refused(state, reply))
        if await db.ask_about_mission(mission_id, text, reply):
            logger.info(
                "Mission %s is not clear (%s), the person is told: %s", mission_id, why, reply
            )
        return {"status": "WAITING_FOR_ANSWER", "tasks": [], "retry_validation": False}

    return node
