"""Part E through the database: a person is asked, an unclear answer is asked again, a yes is used, a no escalates."""

import json

import pytest
from test_c2b_followup import FixtureLLM, cargo, run_step, submit, tasks_of
from test_stress_failures import services as postgres_redis_services

from controllers.QuestionController import QuestionController
from helpers.config import get_settings
from stores.redis.RedisStore import CHANNEL_NAV2_FAILURE

services = postgres_redis_services
NO_WAY = {"decision": "ESCALATE", "reason": "no way to the goal", "patch": None}
ASKS = {"place": "home", "question": "husky1 cannot reach zone C with A-037. Put it at home?"}


def says(meaning, place=None, question=None):
    return {"meaning": meaning, "place": place, "question": question}


async def asked(
    services, monkeypatch, *answers
):  # the LLM reads the person's answers as ``answers``
    db, redis = services
    monkeypatch.setattr(get_settings(), "PERSON_QUESTION_S", 60.0)  # the benchmarks turn it off
    steps = cargo("box_a_037", "zone_c", group="g1", prefix="a_")
    llm = FixtureLLM(
        json.dumps({"mission_summary": "Move a box", "steps": steps}),
        *(json.dumps(reply) for reply in (NO_WAY, ASKS, *answers)),
    )
    abort = {("husky1", "zone_c"): "no progress"}
    result, worker, dispatcher = await submit(
        services, monkeypatch, "Move A-037 to zone C.", llm=llm, abort=abort
    )
    for key in ("a_pick", "a_load"):
        await run_step(db, dispatcher, key, "husky1")
    await db.pool.execute("UPDATE robots SET x = -0.5, y = 2.0 WHERE id = 'husky1'")
    await run_step(db, dispatcher, "a_drive", "husky1")
    [event] = await db.list_pending_failures()
    outcome = await worker.handle_message({"channel": CHANNEL_NAV2_FAILURE, "data": event})
    assert outcome["decision"] == "ASK_PERSON" and outcome["status"] == "WAITING_FOR_PERSON"
    controller = QuestionController(get_settings())

    async def handle(failure):
        return await worker.handle_message({"channel": CHANNEL_NAV2_FAILURE, "data": failure})

    async def reply(text):
        [question] = await controller.list_questions(db)
        await controller.answer(question["id"], text, get_settings().AUTH_API_KEY, db, redis)
        [failure] = await db.list_pending_failures()  # free again: the sweep reads it
        return await handle(failure)

    return result["mission_id"], dispatcher, controller, reply, handle


@pytest.mark.asyncio
async def test_an_unclear_answer_is_asked_again_and_a_yes_moves_the_box(services, monkeypatch):
    db, _ = services
    unclear = says("UNCLEAR", question="May husky1 put A-037 at home?")
    vague = says("APPROVE")  # a yes the LLM names no place for: never used
    yes = says("APPROVE", "staging")  # first another place than asked about: never used unasked
    mission, dispatcher, controller, reply, _ = await asked(
        services, monkeypatch, unclear, vague, yes, yes
    )
    assert await db.list_pending_failures() == []  # waits for the person, not for the sweep
    assert (await db.get_robot("husky1"))["status"] == "BUSY"
    assert (await controller.list_questions(db))[0]["question"] == ASKS["question"]
    assert (await reply("hmm, is there room?"))["decision"] == "ASK_PERSON"
    assert (await controller.list_questions(db))[0]["question"] == unclear["question"]
    assert (await reply("yes"))["decision"] == "ASK_PERSON"
    assert (await reply("no, use the staging area"))["decision"] == "ASK_PERSON"
    assert "staging" in (await controller.list_questions(db))[0]["question"]
    done = await reply("yes")
    assert done["decision"] == "RETRY" and "approved staging instead of zone_c" in str(done)
    by_key = await tasks_of(db, mission)
    assert by_key["a_drive"]["target_node"] == by_key["a_unload"]["target_node"] == "staging"
    assert "question" not in by_key["a_drive"]["params"]
    for key in ("a_drive", "a_unload"):
        await run_step(db, dispatcher, key, "husky1")
    assert (await db.get_mission(mission))["status"] == "COMPLETED"


@pytest.mark.asyncio
@pytest.mark.parametrize("silent", [False, True])
async def test_a_no_or_silence_escalates_as_before(services, monkeypatch, silent):
    db, _ = services
    mission, _, controller, reply, handle = await asked(services, monkeypatch, says("REJECT"))
    if silent:
        await db.pool.execute(
            "UPDATE tasks SET params = jsonb_set(params, '{question,until}', '1') WHERE params ? 'question'"
        )
        [failure] = await db.list_pending_failures()
        out = await handle(failure)
        assert "nobody answered" in out["decision_reason"]
    else:
        out = await reply("no, leave it")
    assert out["decision"] == "ESCALATE" and await controller.list_questions(db) == []
    assert (await db.get_robot("husky1"))["status"] == "MAINTENANCE"
    assert (await db.get_mission(mission))["status"] == "ESCALATED"
