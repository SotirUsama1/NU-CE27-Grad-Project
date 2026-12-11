"""C6 US9 AC1 (T012d): a capability card per robot, from its parts, in the fixed system message."""

from stores.agents.prompts.cards import capability_cards, card
from stores.agents.prompts.compact import compact_system


def test_each_robot_of_the_fleet_has_a_card_in_the_system_message():
    system = compact_system()
    assert system.endswith(capability_cards())
    husky1 = "- husky1: PICK and PLACE boxes up to 10 kg; from a rack shelf only at level 2, at most 0.5 m deep"
    assert husky1 + " and 0.6 m wide; boxes not on a shelf: mass only; no INSPECT" in system
    assert "- husky2: PICK and PLACE boxes up to 5 kg; from a rack shelf only at level 2" in system
    assert "- jackal1: PICK and PLACE boxes up to 3 kg; from a rack shelf only at level 1" in system
    assert capability_cards().splitlines()[-1].endswith("; INSPECT places")


def test_a_carrier_without_an_arm_and_a_scout_get_honest_cards():
    carrier = {"capabilities": ["NAVIGATE", "CARRY"], "specs": {"max_payload_kg": 20.0}}
    scout = {"capabilities": ["NAVIGATE", "INSPECT"], "specs": {"max_payload_kg": 0.0}}
    assert (
        card("cart1", carrier)
        == "- cart1: carries up to 20 kg but has no arm: no PICK or PLACE; no INSPECT"
    )
    assert card("eye1", scout) == "- eye1: no PICK or PLACE; INSPECT places"
