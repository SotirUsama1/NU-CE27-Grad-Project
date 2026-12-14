"""C7 US2: the validator rejects a plan whose boxes one robot would have to hold at once (plan D4, D5)."""

import pytest
from compact_plans import pick, place, plan
from test_planning_easy import BACKEND, fleet

from stores.agents.compact.expand import expand_plan
from stores.agents.interpretation.schema import PlannedMissionDAG
from stores.agents.validator import validate_dag
from stores.topo import TopoGraphStore

A, D, A42 = "box_a_037", "box_d_006", "box_a_042"
SWAP = (
    pick("a", A),
    pick("d", D),
    place("ap", A, f"slot:{D}", "d"),
    place("dp", D, f"slot:{A}", "a"),
)


@pytest.fixture(scope="module")
def topo():
    return TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()


def check(topo, steps, out=("husky1",)):  # default: mir1 is the only carrier left
    robots = [{**r, "status": "MAINTENANCE" if r["id"] in out else "IDLE"} for r in fleet()]
    dag = PlannedMissionDAG.model_validate(expand_plan(plan(*steps)))
    grounded, errors = validate_dag(dag, topo, robots, [])
    return errors if grounded is None else []


def test_a_swap_with_one_carrier_is_rejected_with_the_reason(topo):
    assert check(topo, SWAP) == [
        (
            "Swapping A-037 and D-006 needs 2 robots that can carry them at once, or a free spot in between; "
            "only mir1 can now."
        )
    ]


def test_a_swap_with_two_carriers_passes(topo):
    assert check(topo, SWAP, out=()) == []


def test_a_swap_through_a_free_spot_passes_with_one_carrier(topo):
    steps = (
        pick("a", A),
        place("park", A, "dock"),
        pick("d", D),
        place("dp", D, f"slot:{A}", "a"),
        pick("a2", A),
        place("ap", A, f"slot:{D}", "d"),
    )
    assert check(topo, steps) == []


def test_holding_a_box_while_waiting_for_another_needs_its_pick_ordered(topo):
    waits = (pick("a", A), place("ap", A, f"slot:{D}", "d"), pick("d", D), place("dp", D, "dock"))
    assert check(topo, waits) == [
        (
            "The robot that picks A-037 would hold it while waiting for D-006 to be moved; only mir1 can now: "
            "make A-037's pick wait until D-006 is put down."
        )
    ]
    ordered = (
        pick("d", D),
        place("dp", D, "dock"),
        pick("a", A, "dp"),
        place("ap", A, f"slot:{D}"),
    )
    assert check(topo, ordered) == []
    assert check(topo, waits, out=()) == []


def test_a_three_box_cycle_needs_three_carriers(topo):
    cycle = (
        pick("a", A),
        pick("d", D),
        pick("n", A42),
        place("ap", A, f"slot:{D}", "d"),
        place("dp", D, f"slot:{A42}", "n"),
        place("np", A42, f"slot:{A}", "a"),
    )
    errors = check(topo, cycle, out=())  # the whole fleet: two robots can carry these boxes (husky1, mir1)
    assert len(errors) == 1 and errors[0].startswith(
        "Moving A-037 and D-006 and A-042 around each other's spots needs 3 robots"
    ), errors
