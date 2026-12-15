"""Boxes static in the Gazebo world cannot be picked in Gazebo runs (helpers/fixed_boxes.py, FIXED_BOXES_UNPICKABLE):
S3 of 2026-12-13 chose D-003, which the gripper never held (0 kPa, 5 of 5 picks). Offline nothing changes."""

import json

import pytest

from benchmarks.expectations import EXPECTATIONS
from benchmarks.scenarios.gazebo_l import GAZEBO_SCENARIOS
from helpers.box_catalog import BACKEND
from helpers.config import get_settings
from helpers.fixed_boxes import FIXED, NO_PLACE, load_box_errors, unpickable
from stores.agents.compact.carriers import carriers


def load(box: str) -> dict:
    return {"step_key": f"pick_{box}", "primitive_type": "WAIT_FOR_LOAD", "target_node": box}


@pytest.fixture
def gazebo(monkeypatch):
    monkeypatch.setattr(get_settings(), "FIXED_BOXES_UNPICKABLE", True)


def test_the_catalog_says_which_boxes_move():
    boxes = json.loads((BACKEND / "data" / "box_catalog.json").read_text())["boxes"]
    assert sum(entry["movable"] for entry in boxes.values()) == 50
    assert not boxes["box_d_003"]["movable"] and not boxes["box_c_107"]["movable"]
    assert boxes["box_d_006"]["movable"] and boxes["box_c_104"]["movable"]


def test_offline_every_box_can_still_be_picked():
    assert load_box_errors([load("box_d_003")]) == []
    assert any(not why for why in carriers("box_d_003").values())


def test_in_gazebo_runs_a_static_box_has_no_carrier(gazebo):
    assert set(map(tuple, carriers("box_d_003").values())) == {(FIXED,)}
    assert any(not why for why in carriers("box_d_006").values())


def test_in_gazebo_runs_a_plan_loading_a_static_box_is_rejected(gazebo):
    errors = load_box_errors([load("box_d_003"), load("box_d_006")])
    assert len(errors) == 1 and "box_d_003" in errors[0] and FIXED in errors[0]


def test_in_gazebo_runs_a_shelf_box_with_no_pick_place_cannot_be_picked(gazebo):
    """S9b 2026-12-14: A-007 had no shelf_box_a_007 place in Gazebo; its picks failed 3 times. Since Peter's dd6b88b no
    movable box stands like that (A-007 is static now), so the rule is checked on catalog entries."""
    assert unpickable({"movable": True, "shelf": {"level": 2}, "approach": None}) == NO_PLACE
    assert (
        unpickable({"movable": True, "shelf": {"level": 2}, "approach": "shelf_box_a_037"}) is None
    )
    assert set(map(tuple, carriers("box_a_007").values())) == {(FIXED,)}
    [error] = load_box_errors([load("box_a_007")])
    assert "box_a_007" in error and FIXED in error


def test_gazebo_s3_and_s4_ask_only_for_boxes_that_move():
    s4 = {case.id: case for case in GAZEBO_SCENARIOS}["LH_S4_1"]
    assert "C-104" in s4.text and "C-107" not in s4.text
    assert EXPECTATIONS["LH_S4_1"].deliveries == (("box_c_104", "dock"),)
    assert EXPECTATIONS["LH_S3_1"].deliveries == (("box_d_006", "dock"),)
    assert "box_d_003" in EXPECTATIONS["LH_S3_1"].forbidden
    assert EXPECTATIONS["S4_1"].deliveries == (
        ("box_c_107", "dock"),
    )  # the offline case is unchanged
