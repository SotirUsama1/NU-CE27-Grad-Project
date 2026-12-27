"""H04 (2026-12-27): after a swap a box stands on another box's spot, and picking it from there names two boxes."""

from compact_plans import pick, place, plan
from test_planning_easy import BACKEND, fleet

from helpers.box_catalog import box_conflicts, derive_requirements, find_box, load_box
from helpers.live_state import replay
from stores.agents.compact import expand_plan
from stores.agents.interpretation.schema import PlannedMissionDAG
from stores.agents.validator import validate_dag
from stores.topo import TopoGraphStore

A, D = "box_a_021", "box_d_114"
SWAP_THEN_DOCK = plan(
    pick("a", A),
    pick("d", D),
    place("ap", A, f"slot:{D}", "d"),
    place("dp", D, f"slot:{A}", "a"),
    pick("again", A, "ap"),
    place("dock", A, "dock"),
)


def loads(dag):
    return [step for step in dag["steps"] if step["primitive_type"] == "WAIT_FOR_LOAD"]


def test_the_second_pick_after_a_swap_is_no_conflict():
    dag = expand_plan(SWAP_THEN_DOCK)
    first, _, again = loads(dag)
    assert (again["target_node"], again["params"]["item"]) == (D, A)
    assert "stands_at" not in first["params"]
    assert box_conflicts(dag["steps"]) == []


def test_the_box_keeps_its_size_and_takes_the_spot_it_stands_on():
    derived = derive_requirements(
        expand_plan(SWAP_THEN_DOCK)["steps"], lambda s: s["affinity_group"]
    )
    box = loads({"steps": derived})[2]["params"]["box"]
    spot = find_box(D)[1]["shelf"]
    assert (box["id"], box["rack"], box["side"]) == (A, spot["rack"], spot["side"])
    # a wide box from level 1 on a level 3 spot: its own width, the spot's level
    wide, high = "box_d_129", "box_c_086"
    step = {
        "primitive_type": "WAIT_FOR_LOAD",
        "target_node": high,
        "params": {"item": wide, "stands_at": high},
    }
    found, entry = load_box(step)
    assert found == wide
    assert entry["mass_kg"] == find_box(wide)[1]["mass_kg"]
    assert entry["shelf"]["width_m"] == find_box(wide)[1]["shelf"]["width_m"]
    assert entry["shelf"]["level"] == find_box(high)[1]["shelf"]["level"]


def test_two_boxes_without_the_mark_or_with_another_place_are_refused():
    for mark in ({}, {"stands_at": "dock"}, {"stands_at": A}):
        step = {
            "primitive_type": "WAIT_FOR_LOAD",
            "target_node": D,
            "params": {"item": A, **mark},
        }
        assert len(box_conflicts([step])) == 1, mark


def test_a_later_mission_can_pick_a_swapped_box():
    dag = expand_plan(plan(pick("a", A), place("ap", A, "dock")), {A: D, D: A})
    assert loads(dag)[0]["target_node"] == D
    assert box_conflicts(dag["steps"]) == []


def test_the_replay_knows_which_box_was_picked():
    dag = expand_plan(SWAP_THEN_DOCK)["steps"]
    moves = [{**s, "robot": "mir1" if D in s["affinity_group"] else "husky1"} for s in dag]
    order = ["a_load", "d_load", "ap_unload", "dp_unload", "again_load"]
    moves = [next(m for m in moves if m["step_key"] == key) for key in order]
    live = replay(moves)
    assert live.held == {"husky1": [A]}
    assert live.moved == {D: A}
    assert D in live.free_spots


def test_the_whole_h04_plan_is_accepted_and_goes_to_two_robots():
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    robots = [{**r, "status": "IDLE"} for r in fleet()]
    dag = PlannedMissionDAG.model_validate(expand_plan(SWAP_THEN_DOCK))
    grounded, errors = validate_dag(dag, topo, robots, [])
    assert errors == [] and grounded is not None
