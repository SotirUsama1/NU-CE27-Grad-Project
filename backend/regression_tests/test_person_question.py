"""Part E without the database: which other places are offered for a held box, and how a person's answer is read."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from test_c2b_followup import FixtureLLM, real_fleet
from test_handover import LOADED, TASKS
from test_stress_failures import BACKEND

from stores.agents.new_places import new_places
from stores.agents.person_answer import read_answer
from stores.agents.plain_question import next_question, plain_names
from stores.topo import TopoGraphStore

TOPO = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
FAILURE = {"robot_id": "husky1", "task_id": "2"}
FLEET = [{**r, "status": "BUSY", "x": -0.5, "y": 2.0} for r in real_fleet()]


async def _moves():
    return LOADED


def places(tasks=TASKS, blocked=()):
    db = SimpleNamespace(list_box_moves=_moves)
    return asyncio.run(new_places(db, TOPO, None, tasks, FAILURE, FLEET, list(blocked)))


def test_open_places_and_free_fitting_spots_nearest_first_without_the_goal_or_a_blocked_place():
    held, found = places(blocked=["home"])
    names = [p["place"] for p in found]
    assert held["box"] == "box_a_037" and "box_a_037" in names  # its own spot is free again
    assert {"staging", "zone_a", "zone_c"} <= set(names) and not {"dock", "home"} & set(names)
    assert [p["metres"] for p in found] == sorted(p["metres"] for p in found)
    assert next(p for p in found if p["place"] == "box_a_037")["levels"]


def test_nothing_is_offered_without_a_box_or_on_the_way_to_a_handover_spot():
    assert places([{**TASKS[0], "status": "PENDING"}, *TASKS[1:]]) == (None, [])
    assert places([TASKS[0], {**TASKS[1], "step_key": "drive~ho"}, TASKS[2]]) == (None, [])


@pytest.mark.parametrize(
    "replies, meaning",
    [
        (['{"meaning": "REJECT", "place": null, "question": null}'], "REJECT"),
        (["yes!", '{"meaning": "APPROVE", "place": "home", "question": null}'], "APPROVE"),
        (["yes!", '{"meaning": "MAYBE"}'], "UNCLEAR"),  # never a guess
    ],
)
def test_an_answer_the_llm_cannot_read_is_unclear(replies, meaning):
    question = {"place": "home", "turns": [{"who": "person", "text": "ok"}], "until": 0, "id": "q"}
    llm = FixtureLLM(*replies)
    assert asyncio.run(read_answer(llm, question)).meaning == meaning
    assert json.dumps(question)


def test_a_person_never_reads_the_maps_own_names():
    said = plain_names(
        TOPO, "blocked at cross_D_v-7_n160, box box_a_037 to zone_c, values.front, dock"
    )
    corridor = "the corridor in zone D near the shipping dock conveyor"
    assert said == f"blocked at {corridor}, box A-037 to zone C, values.front, dock"
    for name, node in TOPO.nodes.items():
        if node["type"] in ("aisle", "junction"):
            assert "_" not in plain_names(TOPO, f"it is at {name}."), name


def test_a_new_place_is_asked_about_by_name():
    asked = {"robot": "husky1", "box": "box_a_037", "place": "staging"}
    ask = "Shall I use the centre of zone C?"
    assert next_question(TOPO, asked, "zone_c", ask) == ask
    plain = "May husky1 put box A-037 at zone C? Please answer yes or no."
    assert next_question(TOPO, asked, "zone_c", "Is that fine?") == plain
    back = next_question(TOPO, asked, "box_a_037", "May I put box A-037 there?")
    assert "at its own shelf spot?" in back  # the box's own name is not the place
