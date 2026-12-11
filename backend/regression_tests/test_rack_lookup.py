"""C6 US3 AC2: the boxes on a rack (and level) the mission names are listed for the planner by code."""

from helpers.rack_lookup import mission_box_facts, named_racks, rack_box_facts

D1_LEVEL_2 = ["D-001", "D-003", "D-005", "D-006"]


def test_rack_names_and_levels_are_read():
    text = "Bring something from rack D1_0 level 2, or from rack_a2-1, and again rack d1_0 shelf 2"
    assert named_racks(text) == [("rack_d1_0", 2), ("rack_a2_1", None)]
    assert named_racks("a 2 kg box from the rack near home") == []


def test_a_rack_and_level_lists_every_box_there_with_its_facts():
    facts = rack_box_facts("Bring the lightest box from rack D1_0 level 2 to the dock")
    assert [fact["label"] for fact in facts] == D1_LEVEL_2
    assert {fact["rack"] for fact in facts} == {"rack_d1_0"}
    assert all(fact["in_catalog"] and fact["shelf_level"] == 2 for fact in facts)
    assert {fact["label"]: fact["mass_kg"] for fact in facts}["D-006"] == 2.0


def test_a_rack_without_level_lists_all_its_levels_in_order():
    levels = [fact["shelf_level"] for fact in rack_box_facts("empty rack D1_0")]
    assert levels == sorted(levels) and len(levels) == 10


def test_named_boxes_come_first_and_each_box_once():
    facts = mission_box_facts("Bring D-006 and one other box from rack D1_0 level 2")
    assert [fact["label"] for fact in facts] == ["D-006", "D-001", "D-003", "D-005"]
    assert "rack" not in facts[0]
