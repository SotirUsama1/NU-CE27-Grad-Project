"""H10 and H23 (2026-12-25): a mission that names only a zone or the whole warehouse gets the boxes that can be moved;
every other mission's prompt stays as it was."""

from collections import Counter

import pytest

from benchmarks.scenarios.hard40_texts import TEXTS
from helpers.config import get_settings
from helpers.rack_lookup import mission_box_facts
from stores.agents.prompts.compact import build_compact_messages
from stores.agents.prompts.compact_template import MOVABLE_FACTS, NAMED_FACTS

NO_BOX_NO_RACK = {"H09", "H10", "H23", "H34", "H37", "H39"}


@pytest.fixture
def gazebo(monkeypatch):
    monkeypatch.setattr(get_settings(), "FIXED_BOXES_UNPICKABLE", True)


def listed(text: str) -> bool:
    return any("zone" in fact for fact in mission_box_facts(text))


def user_message(text: str) -> str:
    return build_compact_messages(text, {}, [], [], None, mission_box_facts(text), None)[-1][1]


def test_only_missions_with_no_box_and_no_rack_get_the_list(gazebo):
    assert {case for case, text in TEXTS.items() if listed(text)} == NO_BOX_NO_RACK


def test_the_list_is_every_movable_box_with_its_zone(gazebo):
    facts = mission_box_facts(TEXTS["H10"])
    assert Counter(fact["zone"] for fact in facts) == {"A": 42, "D": 6, "C": 2}
    assert [fact["label"] for fact in facts if fact["zone"] == "C"] == ["C-086", "C-104"]


def test_the_prompt_says_what_the_list_is(gazebo):
    zone, named = user_message(TEXTS["H10"]), user_message(TEXTS["H14"])
    assert MOVABLE_FACTS in zone and NAMED_FACTS not in zone and "box_c_104" in zone
    assert NAMED_FACTS in named and MOVABLE_FACTS not in named and "box_c_104" not in named


def test_offline_nothing_changes():
    assert mission_box_facts(TEXTS["H10"]) == [] and "(none)" in user_message(TEXTS["H10"])
