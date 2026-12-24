"""H03 (2026-12-24): a refused exchange of three boxes is asked again with its own end places and an order that works;
a plan that turns the circle round, or puts a box down in front of a shelf it still needs, goes back."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from stores.agents.cargo_holding import FREE_SPOT
from stores.agents.compact.exchange import advice, changed_errors, circles
from stores.agents.compact.schema import CompactPlan
from stores.agents.compact.temporary_place import in_the_way_errors, open_places
from stores.agents.interpretation import planner_node
from stores.topo.TopoGraphStore import TopoGraphStore

TOPO = TopoGraphStore(str(Path(__file__).resolve().parents[1] / "data/topo_graph.json"))
NODES = TOPO.ensure_loaded().nodes
A, D, B = "box_a_037", "box_d_006", "box_a_042"
ENDS = {A: f"slot:{D}", D: f"slot:{B}", B: f"slot:{A}"}
REFUSED = (
    f"Moving A-037 and D-006 and A-042 around each other's spots needs 3 robots, or {FREE_SPOT}."
)


def answer(*moves) -> dict:
    """Each (box, place) is a PICK and a PLACE, one after the other."""
    steps = []
    for n, (box, at) in enumerate(moves):
        steps.append({"id": f"p{n}", "do": "PICK", "box": box})
        steps.append({"id": f"q{n}", "do": "PLACE", "box": box, "at": at})
        if n:
            steps[-2]["after"] = [f"q{n - 1}"]
    return {"summary": "s", "steps": steps}


GOOD = answer((D, "staging"), (A, ENDS[A]), (B, ENDS[B]), (D, ENDS[D]))
TURNED = answer((B, "staging"), (A, f"slot:{B}"), (D, f"slot:{A}"), (B, f"slot:{D}"))
AT_HOME = answer((B, "home"), (D, ENDS[D]), (A, ENDS[A]), (B, ENDS[B]))


def test_circles_are_found_and_plain_moves_are_not():
    assert circles(ENDS) == [[A, D, B]]
    assert circles({A: f"slot:{D}", D: f"slot:{A}", B: "dock"}) == [[A, D]]
    assert circles({A: "dock", D: "dock"}) == [] and circles({A: f"slot:{A}"}) == []


def test_the_retry_gets_the_end_places_and_an_order_that_works():
    (line,) = advice(ENDS, [REFUSED], NODES)
    order = f"{D} at staging, then {A} at slot:{D}, then {B} at slot:{A}, then {D} at slot:{B}"
    assert order in line and f"{A} at slot:{D}, {D} at slot:{B}, {B} at slot:{A}" in line
    assert "staging" not in advice(ENDS, [REFUSED], NODES, frozenset({"staging"}))[0]
    assert advice(ENDS, ["Another error."], NODES) == []


def test_only_open_floor_is_offered():
    assert open_places(NODES) == ["staging"]


def test_a_turned_circle_and_a_box_in_front_of_the_next_shelf_go_back():
    good, turned, home = (CompactPlan.model_validate(a) for a in (GOOD, TURNED, AT_HOME))
    assert changed_errors(good, ENDS) == [] and in_the_way_errors(good, NODES) == []
    assert len(changed_errors(turned, ENDS)) == 3 and changed_errors(turned, {}) == []
    (error,) = in_the_way_errors(home, NODES)
    assert "at home, right in front of box_a_037" in error and "staging" in error


@pytest.mark.asyncio
async def test_the_planner_node_keeps_the_circle_over_the_retries(monkeypatch):
    feedback = []

    def prompt(*args, validation_feedback=None, **kwargs):
        feedback.append(validation_feedback)
        return []

    monkeypatch.setattr(planner_node, "build_interpretation_messages", prompt)
    first = {
        "summary": "s",
        "steps": [{"do": "PLACE", "box": b, "at": at} for b, at in ENDS.items()],
    }
    replies = iter([TURNED, GOOD])

    async def ask(messages):
        return SimpleNamespace(content=json.dumps(next(replies)))

    llm = SimpleNamespace(ainvoke=ask)
    node = planner_node.make_planner_node(TOPO, None, llm, 5, None, True, True, "compact")
    state = {
        "text": "A-037, D-006, A-042",
        "validation_errors": [REFUSED],
        "compact_candidate": first,
    }
    turned = await node(state)
    assert (
        "An order that works" in feedback[0][1] and "exchange changed" in turned["planning_error"]
    )
    good = await node({**state, **turned, "validation_errors": [turned["planning_error"]]})
    assert good["planning_error"] is None and good["kept_targets"] == ENDS
