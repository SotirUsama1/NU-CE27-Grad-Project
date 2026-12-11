"""C6 US9 AC2 and AC4 (T012c): the live state goes at the end of the compact prompt, short, before the mission."""

from compact_plans import pick, place, plan
from test_live_state import load, unload

from helpers.live_state import replay
from helpers.rack_lookup import mission_box_facts
from stores.agents.compact.rules import compact_errors
from stores.agents.prompts import build_interpretation_messages
from stores.agents.prompts.live import render_live

A, D, D_RACK = "box_a_037", "box_d_006", "rack_d1_0"
FLEET = [
    {"id": "jackal1", "status": "IDLE", "current_node": "home"},
    {"id": "husky2", "status": "BUSY", "current_node": "dock"},
    {"id": "husky1", "status": "BUSY", "current_node": A},
]
WORK = [{"robot": "husky1", "mission_text": "Move A-037 " + "x" * 80, "target_node": f"shelf_{A}"}]
S9 = "Bring a level 2 box from rack D1 0 to the truck after the scout checks it, and A-037 to the dock"


def test_robots_boxes_free_spots_and_blocked_places_are_rendered():
    live = replay([load("husky1", A), load("husky2", D), unload("husky2", "dock", D)])
    text = "Move A-037 and D-006, then fill rack D1 0"
    now = render_live(text, FLEET, live, WORK, mission_box_facts(text), ["zone_c"])
    assert '- husky1: BUSY at box_a_037, holds box_a_037; busy with "Move A-037 xxx' in now
    assert '..." at rack_a2_1' in now and "- husky2: BUSY at dock, holds nothing" in now
    assert now.index("- husky1") < now.index("- husky2") < now.index("- jackal1")
    assert f"- {A}: held by husky1" in now and f"- {D}: at dock" in now
    assert f"- slot:{D} ({D_RACK}, level 2)" in now
    assert now.endswith("Blocked places: zone_c")


def test_the_live_state_is_last_before_the_mission_and_stays_short():
    user = build_interpretation_messages(
        S9,
        {},
        FLEET,
        ["zone_c"],
        box_facts=mission_box_facts(S9),
        variant="compact",
        live=replay([]),
        robot_work=WORK,
    )[1][1]
    assert user.index("Now:\nRobots:") < user.index("Mission: ") and user.endswith(f"Mission: {S9}")
    now = user[user.index("Now:") : user.index("Mission: ")]
    assert len(now) < 600 * 4, len(now)  # US9 AC4: under 600 tokens, at about 4 characters a token


def test_a_place_on_a_free_spot_needs_no_pick_from_it():
    moved = plan(pick("a", A), place("a_put", A, f"slot:{D}"))
    assert "no step picks" in " ".join(compact_errors(moved))
    assert compact_errors(moved, frozenset({D})) == []
    twice = plan(
        *moved.model_dump()["steps"],
        pick("b", "box_a_004"),
        place("b_put", "box_a_004", f"slot:{D}"),
    )
    assert compact_errors(twice, frozenset({D})) == [
        f"PLACE 'b_put' and 'a_put' both use the free spot of {D}."
    ]
