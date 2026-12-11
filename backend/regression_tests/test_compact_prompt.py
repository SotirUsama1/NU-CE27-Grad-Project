"""C6 US3 AC1 and T012: the compact prompt's system message is fixed; all that changes comes after it."""

from stores.agents.prompts import build_interpretation_messages
from stores.agents.prompts.compact import compact_system

SUMMARY = {
    "A": {"boxes": [{"id": "box_a_037", "label": "A-037"}], "landmarks": [], "junctions": []}
}
FLEET = [{"id": "husky1", "status": "IDLE"}]
FACTS = [{"label": "A-037", "id": "box_a_037", "mass_kg": 2.0}]
EVAL_BOXES = (
    "A-037",
    "D-006",
    "D-001",
    "D-003",
    "D-005",
    "C-107",
    "A-009",
    "box_a_037",
    "box_d_006",
)


def messages(text, **kwargs):
    return build_interpretation_messages(text, SUMMARY, variant="compact", **kwargs)


def test_the_system_message_is_byte_identical_across_missions_and_world_states():
    first = messages("Bring A-037 to the dock")
    second = messages(
        "Inspect zone C, then swap D-006 and A-037",
        fleet_state=FLEET,
        quarantined_nodes=["zone_c"],
        box_facts=FACTS,
        validation_feedback=["Step 'x': bad"],
        previous_candidate={"steps": []},
    )
    assert first[0] == second[0] == ("system", compact_system())


def test_no_evaluation_box_or_exchange_answer_is_in_the_system_message():
    assert not [name for name in EVAL_BOXES if name in compact_system()]
    assert "slot:box" not in compact_system()


def test_world_state_facts_and_mission_are_in_the_user_message_mission_last():
    user = messages(
        "Bring A-037 to the dock", fleet_state=FLEET, quarantined_nodes=["zone_c"], box_facts=FACTS
    )[1][1]
    assert "A-037 (id: box_a_037)" in user and "- husky1: IDLE" in user
    assert "Blocked places: zone_c" in user
    assert '"mass_kg": 2.0' in user
    assert user.endswith("Mission: Bring A-037 to the dock")


def test_a_retry_shows_the_previous_answer_and_each_error_once():
    user = messages(
        "Bring A-037 to the dock",
        validation_feedback=["Step 'a' has no PLACE.", "Step 'a' has no PLACE.", " "],
        previous_candidate={"steps": [{"id": "a", "do": "PICK", "box": "box_a_037"}]},
    )[1][1]
    assert '"do": "PICK"' in user
    assert user.count("Step 'a' has no PLACE.") == 1
