"""The chat about an unclear mission: what the model is told, and when the talk ends without a plan."""

import pytest
from test_c2b_followup import FixtureLLM

from helpers.asked import ANSWERED, ASKED
from helpers.config import get_settings
from stores.agents import ask_unclear
from stores.agents.ask_unclear import MAX_QUESTIONS, TOO_LONG, ask_when_unclear
from stores.agents.mission_chat import chat_messages, chat_reply
from stores.agents.prompts.compact import build_compact_messages
from stores.agents.prompts.mission_chat import PLAN_FROM_CHAT
from stores.topo.TopoGraphStore import TopoGraphStore

TOPO = TopoGraphStore("data/topo_graph.json").ensure_loaded()
TALK = f"Take the box{ASKED}Which box?{ANSWERED}what is on A-111?"


class Db:
    asked = None

    async def ask_about_mission(self, mission_id, text, reply):
        self.asked = reply
        return True


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setattr(get_settings(), "ASK_UNCLEAR_MISSIONS", True)  # the benchmarks turn it off


async def node(text, *replies, **answer):
    async def validate(state):
        return {"refused": state["dag_candidate"]["infeasible_reason"]}

    db, candidate = Db(), {"compact_candidate": {"question": "Which box?"}, "dag_candidate": {}}
    candidate |= answer
    out = await ask_when_unclear(validate, db, FixtureLLM(*replies), TOPO)(
        {"mission_id": "m", "text": text, **candidate}
    )
    return out, db.asked


def test_the_model_sees_the_talk_as_a_talk_and_the_boxes_it_may_name(monkeypatch):
    monkeypatch.setattr(get_settings(), "FIXED_BOXES_UNPICKABLE", True)
    (_, system), *talk = chat_messages(TOPO, TALK, "which box it means")
    assert talk == [
        ("user", "Take the box"),
        ("assistant", "Which box?"),
        ("user", "what is on A-111?"),
    ]
    assert "which box it means" in system and "shipping dock conveyor" in system
    assert "A-037, zone A, level 2, 2.0 kg, husky1, mir1" in system
    assert "A-111, zone A" in system and system.count("no robot\n") == 1
    assert "junction" not in system and "rack A" not in system and "{" not in system


@pytest.mark.asyncio
async def test_a_reply_waits_and_a_dropped_mission_or_an_endless_talk_is_refused():
    out, asked = await node(TALK, " Which one?\n- A-037 ")
    assert out["status"] == "WAITING_FOR_ANSWER" and asked == "Which one?\n- A-037"
    assert await node(TALK, "Fine, I drop it.\n[END]") == ({"refused": "Fine, I drop it."}, None)
    long = "x" + f"{ASKED}q{ANSWERED}a" * MAX_QUESTIONS
    assert await node(long) == ({"refused": TOO_LONG}, None)  # the model is not called


@pytest.mark.asyncio
async def test_the_planners_own_words_are_used_when_the_model_gives_no_reply(monkeypatch):
    for replies in ((), (" ",), ("[END]",)):
        assert (await node(TALK, *replies))[1] == "Which box?"
    fixed = {"compact_candidate": {}, "dag_candidate": {"infeasible_reason": "Forgotten."}}
    assert await node(TALK, **fixed) == ({"refused": "Forgotten."}, None)
    monkeypatch.setattr(ask_unclear.get_settings(), "OPENAI_JSON_MODE", True)
    assert await chat_reply(FixtureLLM("Hi"), TOPO, TALK, "Which?") is None


def test_only_a_chat_adds_a_rule_to_the_planners_prompt():
    def prompt(text):
        return build_compact_messages(text, {}, [], [], None, [], None)[1][1]

    assert prompt("A-037 to the dock").endswith("Mission: A-037 to the dock")
    assert prompt(TALK).endswith(f"Mission: {TALK}{PLAN_FROM_CHAT}")
