"""An unclear mission through the database: the planner asks, the answer joins the text, the mission is planned again."""

import json

import pytest
from fastapi import HTTPException
from test_c2b_followup import FixtureLLM, register_real_fleet, tasks_of
from test_stress_failures import BACKEND
from test_stress_failures import services as postgres_redis_services

from controllers.MissionController import MissionController
from controllers.QuestionController import QuestionController
from helpers.config import get_settings
from stores.agents.graph import build_graph
from stores.agents.worker import MissionWorker
from stores.topo.TopoGraphStore import TopoGraphStore

services = postgres_redis_services
SENT = "Take the box there"
FIRST = "Which box,\nand where to?"
PLAN = {
    "summary": "A-037 to the dock",
    "steps": [
        {"id": "a", "do": "PICK", "box": "box_a_037"},
        {"id": "b", "do": "PLACE", "box": "box_a_037", "at": "dock"},
    ],
}


def asks(question):
    return {"summary": "not clear", "infeasible_reason": None, "question": question, "steps": []}


async def sent(services, monkeypatch, *answers):
    """The mission as the website sends it, and ``run``: the worker's sweep over what waits for a plan."""
    db, redis = services
    monkeypatch.setattr(get_settings(), "ASK_UNCLEAR_MISSIONS", True)  # the benchmarks turn it off
    await register_real_fleet(db)
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    llm = FixtureLLM(*(a if isinstance(a, str) else json.dumps(a) for a in answers))
    graph = build_graph(db=db, topo=topo, llm=llm, redis_client=redis, planner_prompt="compact")
    worker = MissionWorker(db=db, topo=topo, redis_client=redis, graph=graph)
    mission = await MissionController().submit_mission(SENT, db, redis, "key-1")
    controller, key = QuestionController(get_settings()), get_settings().AUTH_API_KEY

    async def answer(text):
        [question] = await controller.list_questions(db)
        await controller.answer(question["id"], text, key, db, redis)
        return await worker.sweep_submitted_missions()

    return mission["id"], controller, worker.sweep_submitted_missions, answer


@pytest.mark.asyncio
async def test_it_asks_until_the_mission_is_clear_and_then_plans_it(services, monkeypatch):
    db, redis = services
    mission, controller, run, answer = await sent(
        services, monkeypatch, asks("?"), FIRST, asks("Where to?"), "Fine. Where to?", PLAN
    )
    assert (await run())[0]["status"] == "WAITING_FOR_ANSWER"
    [question] = await controller.list_questions(db)
    assert question["question"] == FIRST and question["robot"] is None
    assert question["mission_id"] == mission and await run() == []  # it waits, nothing is planned
    assert (await answer("A-037"))[0]["status"] == "WAITING_FOR_ANSWER"
    assert (await controller.list_questions(db))[0]["turns"] == [
        {"who": "person", "text": SENT},
        {"who": "llm", "text": FIRST},
        {"who": "person", "text": "A-037"},
        {"who": "llm", "text": "Fine. Where to?"},
    ]
    assert (await answer("to the\ndock"))[0]["status"] == "PLANNED"
    assert await controller.list_questions(db) == [] and len(await tasks_of(db, mission)) == 4
    row = await db.get_mission(mission)
    assert row["text"] == (
        f"{SENT}\nYou asked: {FIRST}\nThey answered: A-037"
        "\nYou asked: Fine. Where to?\nThey answered: to the dock"
    )
    again = await MissionController().submit_mission(SENT, db, redis, "key-1")
    assert again["id"] == mission  # the same submission sent twice is still the same one


@pytest.mark.asyncio
async def test_a_question_about_an_older_text_or_a_canceled_mission_is_dropped(
    services, monkeypatch
):
    db, redis = services
    mission, controller, run, _ = await sent(services, monkeypatch, asks("?"), "Which box?")
    assert not await db.ask_about_mission(mission, "another text", "Which?")
    await run()
    assert not await db.ask_about_mission(mission, SENT, "Asked twice?")
    assert (await controller.list_questions(db))[0]["question"] == "Which box?"
    assert (await db.begin_mission_cancellation(mission))[0] == "CANCELING"
    await db.finish_mission_cancellation(mission, [])
    assert await controller.list_questions(db) == []
    with pytest.raises(HTTPException) as late:
        await controller.answer(mission, "A-037", get_settings().AUTH_API_KEY, db, redis)
    assert late.value.status_code == 404
