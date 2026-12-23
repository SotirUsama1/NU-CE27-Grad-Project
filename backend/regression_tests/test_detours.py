"""Part C step 2: the code finds up to 3 real, different ways round the spot ahead of a stuck robot."""

import itertools
import math

import pytest
from test_stress_failures import BACKEND

from stores.topo import TopoGraphStore
from stores.topo.detour_search import find_detours
from stores.topo.spot_lines import spot_ahead
from tasks.detour_offer import summary
from tasks.drive_distance import ViaDistance

STUCK = (7.4, 14.8)  # the corridor east of zone D, on the way to staging


@pytest.fixture(scope="module")
def topo():
    return TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()


def test_up_to_three_different_ways_none_through_the_spot(topo):
    found = find_detours(topo, *STUCK, "staging", set())
    ways, lines = found["ways"], set(found["spot"]["lines"])
    assert 2 <= len(ways) <= 3 and found["why"] == ""
    for way in ways:
        assert not set(way["keys"]) & lines  # no way goes through the spot ahead
        assert way["length_m"] <= max(2.5 * found["direct_m"], found["direct_m"] + 30)
        nodes = {(round(n["x"], 2), round(n["y"], 2)): n for n in topo.nodes.values()}
        assert all(nodes[tuple(p)]["type"] != "box" for p in way["via"])
    for first, later in itertools.pairwise(ways):
        shared = set(first["keys"]) & set(later["keys"])
        assert len(shared) < 0.9 * len(later["keys"])  # really another way


def test_another_robots_saved_spot_is_avoided_too(topo):
    path = find_detours(topo, *STUCK, "staging", set())["ways"][0]["path"]
    (x, y), (nx, ny) = path[4], path[5]
    other = spot_ahead(topo, x, y, math.atan2(ny - y, nx - x))  # jackal1 stuck in way A's aisle
    closed = set(other["lines"])
    again = find_detours(topo, *STUCK, "staging", closed)
    assert again["ways"] and all(not set(w["keys"]) & closed for w in again["ways"])


def test_no_way_round_a_blocked_goal_says_why(topo):
    found = find_detours(topo, 0.6, 24.0, "staging", set())  # the spot ahead is staging's approach
    assert found["ways"] == [] and "no way round" in found["why"]


def test_the_supervisor_reads_a_short_summary_with_the_robots_near_each_way(topo):
    found = find_detours(topo, *STUCK, "staging", set())
    on_b = found["ways"][1]["path"][2]
    seen = [
        {"id": "mir1", "status": "IDLE", "at": on_b},
        {"id": "jackal1", "status": "BUSY", "at": [30, 30]},
    ]
    told = summary(found, "o1", seen)
    assert told["offer"] == "o1" and told["spot"]["near"] == found["spot"]["name"]
    way = told["ways"][1]
    assert way["robots_near"] == ["mir1 IDLE"] and not {"via", "path", "keys"} & way.keys()
    assert "none_because" not in told


def test_no_via_point_right_before_the_goal(topo):  # husky1 slid past the dock at such a corner
    dock = topo.nodes["dock"]
    ways = find_detours(topo, -1.29, 15.41, "dock", set())["ways"]  # the block of H12
    assert ways and all(math.dist(p, (dock["x"], dock["y"])) >= 3 for w in ways for p in w["via"])


def test_progress_along_a_detour_is_measured_through_its_via_points():
    distance = ViaDistance([[0, 0], [0, 10]], (10, 10))
    assert distance.left((0, -5)) == pytest.approx(5 + 10 + 10)
    assert distance.left((0, 0.5)) == pytest.approx(9.5 + 10)  # via 1 passed
    assert distance.left((0, 9.4)) == pytest.approx(math.dist((0, 9.4), (10, 10)))  # via 2 passed
