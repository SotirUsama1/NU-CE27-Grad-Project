"""Which places a mission's text allows instead of its destination (stores/agents/text_fallback.py), and the faults
of the hard missions H28, H29 and H31 (benchmarks/live_faults.py)."""

import pytest
from test_planning_easy import BACKEND

from benchmarks.live_faults import LiveFaults
from benchmarks.scenarios.hard40 import FAULTS
from benchmarks.scenarios.hard40_texts import TEXTS
from stores.agents.text_fallback import fallback_places
from stores.topo import TopoGraphStore

A = "box_a_037"


@pytest.fixture(scope="module")
def topo():
    return TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()


@pytest.mark.parametrize(
    ("text", "places"),
    [
        (TEXTS["H26"], {"zone_c"}),
        (TEXTS["H17"], {"staging", "zone_c"}),
        (
            "Take A-037 to staging; if the way is blocked, take it to the centre of zone C.",
            {"zone_c"},
        ),
        ("Take A-037 to staging or, if that fails, home. Then bring D-006 to the dock.", {"home"}),
        (TEXTS["H30"], set()),
        ("Take A-037 to staging and D-006 to the dock.", set()),
    ],
)
def test_only_a_place_named_after_a_condition_is_allowed(topo, text, places):
    assert fallback_places(text, topo) == places


def step(kind, node, box=A):
    return {
        "id": "t",
        "primitive_type": kind,
        "target_node": node,
        "affinity_group": f"cargo_{box}",
    }


def test_h28_the_first_robot_breaks_down_and_the_other_one_does_not():
    live, go = LiveFaults(FAULTS["H28"]), step("NAVIGATE_TO", A)
    assert live.check("husky1", go) and live.check("mir1", go) is None
    assert live.check("husky1", step("NAVIGATE_TO", "dock"))


def test_h29_the_spot_is_closed_to_the_other_box_only():
    live = LiveFaults(FAULTS["H29"])
    assert live.check("husky1", step("NAVIGATE_TO", A)) is None
    assert live.check("mir1", step("NAVIGATE_TO", A, "box_d_006"))
    assert live.check("mir1", step("WAIT_FOR_UNLOAD", A, "box_d_006")) is None


def test_h31_the_pick_then_the_drive_fail_once_each():
    live, load, go = (
        LiveFaults(FAULTS["H31"]),
        step("WAIT_FOR_LOAD", A),
        step("NAVIGATE_TO", "dock"),
    )
    assert [bool(live.check("mir1", s)) for s in (load, load, go, go)] == [True, False, True, False]
