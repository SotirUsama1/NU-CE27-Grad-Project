"""C6 T009: with the "compact" prompt variant the planner node reads a compact answer, checks it, expands it."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from compact_plans import EASY

from stores.agents.interpretation import planner_node
from stores.agents.interpretation.planner_node import make_planner_node
from stores.topo.TopoGraphStore import TopoGraphStore

pytestmark = pytest.mark.asyncio
TOPO = TopoGraphStore(str(Path(__file__).resolve().parents[1] / "data/topo_graph.json"))


class OneAnswer:
    def __init__(self, answer: dict):
        self.answer = json.dumps(answer)

    async def ainvoke(self, messages):
        return SimpleNamespace(content=self.answer)


@pytest.fixture(autouse=True)
def no_prompt(monkeypatch):
    """The compact prompt itself is F2 (T010); here only the answer path is under test."""
    monkeypatch.setattr(planner_node, "build_interpretation_messages", lambda *a, **k: [])


async def plan(answer: dict, variant: str = "compact") -> dict:
    node = make_planner_node(
        TOPO.ensure_loaded(), None, OneAnswer(answer), 5, None, True, True, variant
    )
    return await node({"text": "Check the dock; move A-037 and D-006 to the dock."})


async def test_a_correct_compact_answer_becomes_the_expanded_dag():
    answer = EASY["EASY_PARALLEL_TRUCK_GATE"].model_dump()
    state = await plan(answer)
    assert state["planning_error"] is None
    assert state["compact_candidate"] == answer
    keys = [step["step_key"] for step in state["dag_candidate"]["steps"]]
    assert keys[:2] == ["check_go", "check_check"]


async def test_a_broken_rule_goes_back_as_a_validator_error():
    answer = {
        "summary": "s",
        "steps": [{"id": "a", "do": "PLACE", "box": "box_a_037", "at": "dock"}],
    }
    state = await plan(answer)
    assert state["dag_candidate"] is None
    assert state["planning_failure"] == {"stage": "validator"}
    assert "no earlier step picks it up" in state["planning_error"]


async def test_a_wrong_field_goes_back_as_a_schema_error():
    answer = {"summary": "s", "steps": [{"id": "a", "do": "PICK", "box": "b", "robot": "husky1"}]}
    state = await plan(answer)
    assert state["planning_failure"] == {"stage": "schema"}
    assert "robot" in state["planning_error"]


async def test_other_variants_keep_the_answer_as_the_dag():
    answer = {"mission_summary": "s", "steps": []}
    state = await plan(answer, variant="c5_easy")
    assert state == {"dag_candidate": answer, "planning_error": None, "planning_failure": None}
