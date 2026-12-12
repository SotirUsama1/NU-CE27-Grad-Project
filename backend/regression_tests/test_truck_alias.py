"""C6 T015a: the delivery truck is loaded at the dock conveyor, so "truck" grounds to the dock (spec O5)."""

from stores.agents.interpretation import build_grounding_index, ground_location
from stores.agents.prompts import render_location_summary
from stores.topo import TopoGraphStore

TOPO = TopoGraphStore("data/topo_graph.json").ensure_loaded()


def test_truck_and_delivery_truck_are_names_of_the_dock() -> None:
    index = build_grounding_index(TOPO.location_summary())
    assert ground_location(index, "delivery truck", exact=True) == ("dock", "dock")
    assert ground_location(index, "the truck", exact=True) == ("dock", "dock")
    assert ground_location(index, "shipping dock conveyor", exact=True) == ("dock", "dock")


def test_the_old_truck_node_is_the_staging_area_and_still_a_dock() -> None:
    assert "truck" not in TOPO.nodes
    assert TOPO.nodes["staging"]["type"] == "dock"


def test_the_places_list_says_the_dock_loads_the_truck() -> None:
    places = render_location_summary(TOPO.location_summary())
    assert (
        "shipping dock conveyor, also called delivery truck, also called truck (dock; id: dock)"
        in places
    )
