"""What a robot sees reaches the supervisor (values.seen), and its CLEAR_WAY / WAIT answers are checked (docs/plans/
PLAN.md group 3, #19). S10 2026-12-14: husky1's three dock failures said only "Navigation failed"."""

import json
import time
from types import SimpleNamespace

import pytest

from stores.agents import triage_dag
from stores.agents.clear_way import TriageDecision, move_outcome
from tasks.parking.situation import seen

SEEN = {"robots": [{"id": "jackal1", "status": "IDLE"}, {"id": "mir1", "status": "BUSY"}]}
FAILURE = {"task_id": "t1", "values": {"seen": SEEN}}


def answer(**fields):
    return TriageDecision.model_validate({"reason": "in the way", "patch": None, **fields})


@pytest.mark.parametrize(
    ("fields", "error"),
    [
        ({"decision": "CLEAR_WAY", "robot": "husky2"}, "not in values.seen"),
        ({"decision": "CLEAR_WAY", "robot": "mir1"}, "not IDLE"),
        ({"decision": "WAIT", "seconds": 600}, "between 5 and 120"),
        ({"decision": "WAIT"}, "between 5 and 120"),
    ],
)
def test_a_wrong_move_goes_back_to_the_llm(fields, error):
    outcome, errors = move_outcome(answer(**fields), FAILURE, [])
    assert outcome is None and error in errors[0]


def test_a_valid_move_is_a_retry_with_task_params():
    outcome, _ = move_outcome(answer(decision="CLEAR_WAY", robot="jackal1"), FAILURE, [])
    assert outcome["decision"] == "RETRY" and outcome["retry_params"]["clear_way"] == "jackal1"
    assert 10 < outcome["retry_params"]["wait_until"] - time.time() <= 15  # while jackal1 leaves
    outcome, _ = move_outcome(answer(decision="WAIT", seconds=30), FAILURE, [])
    assert 25 < outcome["retry_params"]["wait_until"] - time.time() <= 30


async def _value(value):
    return value


@pytest.mark.asyncio
async def test_triage_corrects_a_wrong_clear_way_on_the_second_answer(monkeypatch):
    replies = iter(
        [{"decision": "CLEAR_WAY", "robot": "mir1"}, {"decision": "CLEAR_WAY", "robot": "jackal1"}]
    )
    prompts = []

    def ask(messages):
        prompts.append(messages)
        reply = json.dumps({**next(replies), "reason": "on the dock", "patch": None})
        return _value(SimpleNamespace(content=reply))

    monkeypatch.setattr(triage_dag, "get_planning_world_state", lambda db, redis: _value(([], [])))
    db = SimpleNamespace(list_mission_tasks=lambda _: _value([]))
    mission = {"id": "m1", "text": "t", "plan": {"steps": []}}
    result = await triage_dag.triage_dag(
        db, SimpleNamespace(ainvoke=ask), None, None, mission, FAILURE, 0, 2
    )
    assert result["retry_params"]["clear_way"] == "jackal1" and len(prompts) == 2
    assert "not IDLE" in str(prompts[1])


@pytest.mark.asyncio
async def test_the_report_names_the_robot_on_the_goal():
    poses = {
        "husky1": (0.44, 20.83, 0.4),
        "jackal1": (-1.2, 24.1, 3.1),
        "mir1": (-2.31, 24.11, 0.3),
    }
    db = SimpleNamespace(
        list_all_robots=lambda: _value(
            [{"id": "jackal1", "status": "IDLE"}, {"id": "mir1", "status": "BUSY"}]
        ),
        claimed_steps=lambda: _value({"mir1": "d006_to_truck_unload to dock"}),
    )
    bridge = SimpleNamespace(
        poses=poses, node_xy=lambda n: (-1.84, 24.2), traffic={"mir1": "STOP jackal1"}
    )
    report = await seen(SimpleNamespace(rosbridge_client=bridge, db=db), "husky1", "dock")
    assert report["me"]["goal_m"] == pytest.approx(4.07, abs=0.01)
    first, second = report["robots"]
    assert (first["id"], first["on_goal"], first["status"]) == ("mir1", True, "BUSY")
    assert first["doing"] == "d006_to_truck_unload to dock" and first["traffic"] == "STOP jackal1"
    assert (second["id"], second["on_goal"], second["doing"]) == ("jackal1", True, "nothing")
