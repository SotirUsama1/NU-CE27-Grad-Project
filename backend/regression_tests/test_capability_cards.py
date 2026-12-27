"""C6 US9 AC1 (T012d): a capability card per robot, from its parts, in the fixed system message."""

from stores.agents.prompts.cards import capability_cards, card
from stores.agents.prompts.compact import compact_system


def test_each_robot_of_the_fleet_has_a_card_in_the_system_message():
    system = compact_system()
    assert system.endswith(capability_cards())
    ur10e = "PICK and PLACE boxes up to 10 kg; from a rack shelf only at level"
    rest = ", at most 0.85 m deep and 0.65 m wide; boxes not on a shelf: mass only; no INSPECT"
    assert f"- husky1: {ur10e} 2{rest}" in system
    assert f"- mir1: {ur10e} 2 or 3 or 4{rest}" in system
    assert (
        "- jackal1: PICK and PLACE boxes up to 3 kg; from a rack shelf only at level 1," in system
    )
    jackal1 = next(
        line for line in capability_cards().splitlines() if line.startswith("- jackal1:")
    )
    assert jackal1.endswith("; INSPECT places")


def test_a_carrier_without_an_arm_and_a_scout_get_honest_cards():
    carrier = {"capabilities": ["NAVIGATE", "CARRY"], "specs": {"max_payload_kg": 20.0}}
    scout = {"capabilities": ["NAVIGATE", "INSPECT"], "specs": {"max_payload_kg": 0.0}}
    assert (
        card("cart1", carrier)
        == "- cart1: carries up to 20 kg but has no arm: no PICK or PLACE; no INSPECT"
    )
    assert card("eye1", scout) == "- eye1: no PICK or PLACE; INSPECT places"
