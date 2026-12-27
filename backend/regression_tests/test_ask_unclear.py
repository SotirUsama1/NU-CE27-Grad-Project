"""The planner asks about a mission text that is not clear: the text it is planned from again, and when it asks."""

import pytest
from pydantic import ValidationError

from helpers.asked import ANSWERED, ASKED, as_said, first_text, own_words, times_asked, turns
from helpers.config import get_settings
from helpers.rack_lookup import mission_box_facts
from stores.agents.ask_unclear import open_point
from stores.agents.box_choice import offered
from stores.agents.compact.expand import expand_plan
from stores.agents.compact.schema import CompactPlan

TALK = f"Take the box to the dock.{ASKED}Which box, A-037 or A-042?{ANSWERED}A-037"


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(get_settings(), "ASK_UNCLEAR_MISSIONS", True)  # the benchmarks turn it off


def test_a_mission_without_a_question_is_read_as_before():
    text = "Take A-037\nto the dock"
    assert own_words(text) == first_text(text) == text and times_asked(text) == 0


def test_the_question_is_not_the_persons_word():
    assert first_text(TALK) == "Take the box to the dock." and times_asked(TALK) == 1
    assert own_words(TALK) == "Take the box to the dock.\n A-037"
    assert offered(TALK, "box_a_037") == set()  # "A-037 or A-042" was the planner's
    assert offered("A-037 or A-042 to the dock", "box_a_037") == {"box_a_042"}


def test_the_planner_gets_the_boxes_of_the_question_and_the_movable_ones(monkeypatch):
    assert {f["id"] for f in mission_box_facts(TALK)} == {"box_a_037", "box_a_042"}
    monkeypatch.setattr(get_settings(), "FIXED_BOXES_UNPICKABLE", True)
    vague = mission_box_facts(TALK.replace(f"{ANSWERED}A-037", f"{ANSWERED}any box of zone D"))
    assert [f["id"] for f in vague[:2]] == ["box_a_037", "box_a_042"] and len(vague) == 50
    assert all(f["zone"] == f["label"][0] for f in vague)  # the two of the question as well


def test_a_question_has_no_steps_and_is_a_refusal_when_it_is_not_asked():
    assert CompactPlan(summary="s", question="Which box?").infeasible_reason == "Which box?"
    step = {"id": "a", "do": "INSPECT", "at": "dock"}
    with pytest.raises(ValidationError, match="not both"):
        CompactPlan.model_validate({"summary": "s", "question": "Which?", "steps": [step]})


def test_a_plan_without_steps_always_says_why():
    fixed = {"item": "box_a_111", "reason": "It is fixed in place."}
    for more, why in (({}, "s"), ({"rejected": [fixed]}, fixed["reason"])):
        plan = CompactPlan.model_validate({"summary": "s", **more})
        assert expand_plan(plan)["infeasible_reason"] == why


def test_what_is_talked_about(on, monkeypatch):
    unclear = {"text": "Take the box there", "compact_candidate": {"question": "Which box?"}}
    assert open_point(unclear) == "Which box?"
    assert open_point({**unclear, "planning_error": "not JSON"}) is None
    fixed = {"compact_candidate": {}, "dag_candidate": {"infeasible_reason": "A-111 is fixed"}}
    assert open_point({**fixed, "text": "A-111 to the dock"}) is None  # refused, as before
    assert open_point({**fixed, "text": TALK}) == "A-111 is fixed"  # they talk already
    assert open_point({"text": TALK, "compact_candidate": {}, "dag_candidate": {}}) is None
    monkeypatch.setattr(get_settings(), "ASK_UNCLEAR_MISSIONS", False)
    assert open_point(unclear) is None and open_point({**fixed, "text": TALK}) is None


def test_the_talk_is_kept_turn_by_turn_with_its_lines():
    reply = as_said(f" Two boxes:\n- A-037\n- A-042{ANSWERED}both ")
    assert reply == "Two boxes:\n- A-037\n- A-042\nAnswer: both"
    text = f"Take it{ASKED}{reply}{ANSWERED}A-037"
    said = [("person", "Take it"), ("llm", reply), ("person", "A-037")]
    assert [(turn["who"], turn["text"]) for turn in turns(text)] == said
    assert own_words(text) == "Take it\n A-037" and turns("Take it") == [
        {"who": "person", "text": "Take it"}
    ]


def test_a_stuck_robot_asks_nobody_unless_it_is_switched_on():
    assert type(get_settings()).model_fields["PERSON_QUESTION_S"].default == 0
    assert type(get_settings()).model_fields["ASK_UNCLEAR_MISSIONS"].default is True
