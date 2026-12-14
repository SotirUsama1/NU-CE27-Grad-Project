"""C6 T015c: the box facts name the robots that can pick and carry each box, by the validator's own check."""

from stores.agents.compact.carriers import carriers, with_carriers


def test_a_small_level_2_box_is_carried_by_both_huskies_and_the_mir() -> None:
    assert with_carriers({"id": "box_d_006"})["robots_that_can_carry"] == ["husky1", "mir1"]


def test_a_box_no_robot_can_carry_says_why() -> None:
    fact = with_carriers({"id": "box_d_001"})
    assert fact["robots_that_can_carry"] == []
    assert "husky1: too wide" in fact["why_none"]
    assert "jackal1: too heavy, shelf level out of reach, too wide" in fact["why_none"]


def test_a_heavy_floor_box_goes_to_the_ur10e_robots_only() -> None:
    assert carriers("box_c_107") == {
        "husky1": [],
        "jackal1": ["too heavy"],
        "mir1": [],
    }


def test_a_level_1_box_goes_to_jackal1() -> None:
    assert with_carriers({"id": "box_a_009"})["robots_that_can_carry"] == ["jackal1"]


def test_facts_without_a_catalog_id_are_left_as_they_are() -> None:
    assert with_carriers({"label": "X-1", "in_catalog": False}) == {
        "label": "X-1",
        "in_catalog": False,
    }
    assert carriers("box_nowhere") == {}
    assert with_carriers({"id": "box_nowhere"}) == {"id": "box_nowhere"}
