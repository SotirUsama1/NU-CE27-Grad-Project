"""Part E (docs/plans/RECOVERY_PLAN.md): before a robot that holds a box is escalated, the LLM may propose another
place for the box, and a person approves or rejects it (GET /questions, POST /questions/{id}/answer).

The code lists the places (new_places.py), the LLM picks one and writes the question. The robot stays where it is,
BUSY with its box, and the rest of the mission goes on. person_answer.py reads the answer. No box held, no place,
no LLM, or PERSON_QUESTION_S = 0: escalated at once, as before."""

from __future__ import annotations

import logging
import time
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from helpers.config import get_settings
from stores.agents.interpretation import extract_json, get_planning_world_state
from stores.agents.new_places import new_places
from stores.agents.plain_question import plain_names
from stores.agents.prompts.person import ASK, person_messages
from stores.agents.side_effects import hold_robot_for_human
from stores.agents.state import Decision

logger = logging.getLogger(__name__)


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    place: str | None
    question: str = ""


def waiting(question: dict) -> dict:
    return {
        "decision": Decision.ASK_PERSON,
        "decision_reason": question["turns"][-1]["text"],
        "status": "WAITING_FOR_PERSON",
    }


async def escalate_or_ask(db, llm, topo, redis, failure: dict, result: dict) -> dict:
    """The question's outcome when a person is asked; else the robot is held and ``result`` (an ESCALATE) stands."""
    if None not in (db, llm, topo) and failure.get("event_id") and failure.get("mission_id"):
        try:
            asked = await ask_person(db, llm, topo, redis, failure, result["decision_reason"])
        except Exception:  # asking must never stop an escalation
            logger.exception("Could not ask a person about %s", failure.get("robot_id"))
            asked = None
        if asked is not None:
            return asked
    if db is not None:
        await hold_robot_for_human(db, failure)
    return result


async def ask_person(db, llm, topo, redis, failure: dict, why: str) -> dict | None:
    wait_s = get_settings().PERSON_QUESTION_S
    mission = await db.get_mission(failure["mission_id"]) if wait_s > 0 else None
    if not mission or "steps" not in (mission.get("plan") or {}):
        return None
    tasks = await db.list_mission_tasks(mission["id"])
    fleet, blocked = await get_planning_world_state(db, redis)
    held, places = await new_places(db, topo, redis, tasks, failure, fleet, blocked)
    if not places:
        return None
    facts = {
        "mission": mission["text"],
        "robot": failure["robot_id"],
        "box": held["box"],
        "goal": held["failed"]["target_node"],
        "why": plain_names(topo, why),
        "places": [{k: v for k, v in place.items() if k != "levels"} for place in places],
    }
    names, errors = [place["place"] for place in places], []
    for _ in (1, 2):
        try:
            reply = await llm.ainvoke(person_messages(ASK, facts, errors))
            proposal = Proposal.model_validate(extract_json(reply.content))
        except Exception as exc:  # noqa: BLE001 - malformed output or transport failure
            errors = [str(exc)]
            continue
        if proposal.place is None:
            return None
        if proposal.place in names and proposal.question.strip():
            break
        errors = [f"place must be one of {names}, with a question."]
    else:
        return None
    question = {**facts, "id": uuid4().hex, "place": proposal.place, "until": time.time() + wait_s}
    question["turns"] = [{"who": "llm", "text": plain_names(topo, proposal.question.strip())}]
    if await db.save_question(failure, question, 0):
        logger.warning("QUESTION for a person (%s): %s", question["id"], proposal.question)
    return waiting(question)  # not saved: the same failure was read twice and is asked already
