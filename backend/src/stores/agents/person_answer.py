"""Part E: what a person's answer to a robot's question means (ask_person.py). The LLM reads it: APPROVE sends the box
to the place asked about, REJECT escalates, UNCLEAR asks the person again. The code guards the yes: only the place
that was asked about is ever used, so another place the person names becomes a new question. An answer the LLM cannot
read is asked again too; after MAX_QUESTIONS questions, or no answer in PERSON_QUESTION_S, the robot is escalated."""

from __future__ import annotations

import logging
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict

from helpers.config import get_settings
from stores.agents.ask_person import waiting
from stores.agents.interpretation import extract_json, get_planning_world_state
from stores.agents.new_places import new_places
from stores.agents.prompts.person import READ, person_messages
from stores.agents.side_effects import hold_robot_for_human
from stores.agents.state import Decision
from stores.redis.blocked_spots import save_offered_spot

logger = logging.getLogger(__name__)
MAX_QUESTIONS = 4


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    meaning: Literal["APPROVE", "REJECT", "UNCLEAR"]
    place: str | None = None
    question: str | None = None


async def question_of(db, failure: dict) -> dict | None:
    """The question asked about this failure, None when there is none."""
    if db is None or not failure.get("event_id") or not hasattr(db, "save_question"):
        return None
    params = ((await db.get_task(failure["task_id"])) or {}).get("params") or {}
    return params.get("question")


async def answer_outcome(db, llm, topo, redis, failure: dict, question: dict) -> dict:
    turns = question["turns"]
    if turns[-1]["who"] == "llm":
        if question["until"] > time.time():
            return waiting(question)  # the failure was read twice
        return await _escalate(db, failure, "nobody answered the question in time")
    answer = await read_answer(llm, question)
    if answer.meaning == "REJECT":
        return await _escalate(db, failure, f"a person rejected {question['place']}")
    if answer.meaning == "APPROVE" and answer.place in (None, question["place"]):
        return await _use(db, topo, redis, failure, question)
    if sum(turn["who"] == "llm" for turn in turns) >= MAX_QUESTIONS:
        return await _escalate(db, failure, f"no clear answer after {MAX_QUESTIONS} questions")
    names = [place["place"] for place in question["places"]]
    place = answer.place if answer.place in names else question["place"]
    text = (answer.question or "").strip()
    if not text or place != question["place"] and place not in text:
        text = f"May {question['robot']} put {question['box']} at {place}? Please answer yes or no."
    again = {**question, "place": place, "until": time.time() + get_settings().PERSON_QUESTION_S}
    again["turns"] = [*turns, {"who": "llm", "text": text}]
    if await db.save_question(failure, again, len(turns)):
        logger.warning("QUESTION for a person (%s): %s", question["id"], text)
    return waiting(again)


async def read_answer(llm, question: dict) -> Answer:
    errors: list[str] = []
    facts = {k: v for k, v in question.items() if k not in ("id", "until")}
    for _ in (1, 2):
        try:
            reply = await llm.ainvoke(person_messages(READ, facts, errors))
            return Answer.model_validate(extract_json(reply.content))
        except Exception as exc:  # noqa: BLE001 - malformed output or transport failure
            errors = [str(exc)]
    return Answer(meaning="UNCLEAR")


async def _use(db, topo, redis, failure: dict, question: dict) -> dict:
    place, tasks = question["place"], await db.list_mission_tasks(failure["mission_id"])
    fleet, blocked = await get_planning_world_state(db, redis)
    held, places = await new_places(db, topo, redis, tasks, failure, fleet, blocked)
    spot = next((p for p in places if p["place"] == place), None)
    if spot is None:  # taken or blocked while the person was thinking
        return await _escalate(db, failure, f"{place} was approved but is no longer free")
    if redis is not None:  # what blocks the way stays there: the new drive goes round it
        await save_offered_spot(redis, failure, "the way to the first goal was blocked")
    if not await db.use_new_place(failure, held["unload"]["id"], place, spot["levels"]):
        return waiting(question)  # the mission moved on (cancelled) or this answer was used already
    reason = f"a person approved {place} instead of {question['goal']}"
    logger.info("%s: %s", failure["robot_id"], reason)
    params = {"attempts": 0, "asked_for": question["goal"]}  # a new goal: a fresh budget
    return {"decision": Decision.RETRY, "decision_reason": reason, "retry_params": params}


async def _escalate(db, failure: dict, reason: str) -> dict:
    await hold_robot_for_human(db, failure)
    logger.warning("Escalating task %s: %s", failure.get("task_id"), reason)
    return {"decision": Decision.ESCALATE, "decision_reason": reason, "status": "ESCALATED"}
