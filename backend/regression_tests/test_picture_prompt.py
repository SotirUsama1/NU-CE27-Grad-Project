"""The camera picture of a failed drive reaches the supervisor LLM (stores/agents/picture_prompt.py) only when the
model reads pictures and the picture is there; otherwise the message is the same text as before."""

import json
from types import SimpleNamespace

import pytest

from stores.agents import triage_dag
from stores.agents.picture_prompt import PICTURE_NOTE, reads_pictures
from stores.agents.prompts.drive_rules import DRIVE_RULES


class FakeRedis:
    def __init__(self):
        self.data = {}

    async def get(self, key):
        return self.data.get(key)


async def _value(value):
    return value


async def triage(llm_flags, redis, camera):
    prompts = []

    async def ask(messages):
        prompts.append(messages)
        return SimpleNamespace(
            content=json.dumps(
                {"decision": "ESCALATE", "reason": "Camera: a pallet.", "patch": None}
            )
        )

    llm = SimpleNamespace(ainvoke=ask, **llm_flags)
    db = SimpleNamespace(list_mission_tasks=lambda _: _value([]))
    mission = {"id": "m1", "text": "t", "plan": {"steps": []}}
    lost = {"task_id": "t1", "robot_id": "husky1", "values": {"camera": camera}}
    result = await triage_dag.triage_dag(
        db, llm, None, SimpleNamespace(redis=redis), mission, lost, 0, 2
    )
    return result, prompts[0][-1][1]


@pytest.mark.asyncio
async def test_a_claude_supervisor_sees_the_picture(monkeypatch):
    monkeypatch.setattr(triage_dag, "get_planning_world_state", lambda db, redis: _value(([], [])))
    redis = FakeRedis()
    redis.data["camera:picture:p1"] = "iVBORw0K"
    result, user = await triage(
        {"accepts_pictures": True}, redis, {"picture": "p1", "robot": "husky1"}
    )
    assert result["decision"] == "ESCALATE" and result["decision_reason"] == "Camera: a pallet."
    text, note, picture = user
    assert json.loads(text)["failure_context"]["values"]["camera"]["picture"] == "p1"
    assert "husky1's front camera" in note and picture["source"]["data"] == "iVBORw0K"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("flags", "stored", "camera"),
    [
        ({}, True, {"picture": "p1"}),  # a text-only model (Qwen / OpenAI)
        ({"accepts_pictures": True}, False, {"picture": "p1"}),  # gone from Redis
        (
            {"accepts_pictures": True},
            True,
            {"picture": None, "detail": "no picture from the camera"},
        ),
    ],
)
async def test_otherwise_the_message_stays_text(monkeypatch, flags, stored, camera):
    monkeypatch.setattr(triage_dag, "get_planning_world_state", lambda db, redis: _value(([], [])))
    redis = FakeRedis()
    if stored:
        redis.data["camera:picture:p1"] = "iVBORw0K"
    _, user = await triage(flags, redis, camera)
    assert isinstance(user, str)


def test_a_wrapped_claude_still_reads_pictures():
    claude = SimpleNamespace(accepts_pictures=True)
    assert reads_pictures(SimpleNamespace(llm=claude)) and reads_pictures(claude)
    assert not reads_pictures(SimpleNamespace(llm=SimpleNamespace())) and not reads_pictures(None)


def test_the_lidar_rule_and_the_picture_note_agree_on_a_clear_floor():
    """H08 2026-12-24: the note said RETRY for a clear picture, the lidar rule said a hidden thing stays: REROUTE."""
    rule = DRIVE_RULES[DRIVE_RULES.index("values.front (") :]
    assert "RETRY, not REROUTE" in rule and "With values.no_progress and front_m over 1 m" in rule
    assert "Nothing in the way: RETRY" in PICTURE_NOTE
    for exception in ("no_progress", "found no path"):  # a real thing the picture does not show
        assert exception in rule
    assert (
        "values.no_progress, values.closed or a reason that says no path was found" in PICTURE_NOTE
    )
