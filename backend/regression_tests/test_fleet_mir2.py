"""The fourth robot, mir2, is a switch (FLEET_MIR2=1): its fleet file is fleet_specs.json plus a second mir1, and the
three-robot fleet never sees it."""

import json

from test_stress_failures import BACKEND

from tasks.parking.spots import wait_spots

DATA = BACKEND / "data"


def robots(name: str) -> dict:
    return json.loads((DATA / name).read_text())["robots"]


class Graph:
    nodes = json.loads((DATA / "topo_graph.json").read_text())["nodes"]


def test_the_file_is_the_fleet_plus_a_second_mir1():
    three = robots("fleet_specs.json")
    assert robots("fleet_specs_mir2.json") == {**three, "mir2": three["mir1"]}


def test_mir2_has_its_own_waiting_place_that_no_other_robot_uses():
    assert "wait_mir2" in wait_spots(Graph, "mir2") and "wait_mir1" not in wait_spots(Graph, "mir2")
    assert all("wait_mir2" not in wait_spots(Graph, robot) for robot in robots("fleet_specs.json"))
